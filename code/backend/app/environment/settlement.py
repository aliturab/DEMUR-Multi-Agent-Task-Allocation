
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, replace
from random import Random

from web3 import Web3

from app.environment.calibration import calibrated_threshold, count_sprt_boundary
from app.environment.chain_client import SubmitterChainClient, TxOutcome
from app.environment.config import EnvironmentConfig, audit_sigma_for_rules
from app.services.evaluator import sit_wad_from_outcome
from app.services.task_execution.prob_engine import compute_cap_match


TERMINAL_STATUSES = frozenset({4, 5})
WAD = 10**18
WAD_F = float(WAD)


@dataclass
class AuditState:

    round_index: int = 0
    agents: dict[str, dict] = field(default_factory=dict)
    margins: dict[int, float] = field(default_factory=dict)

    def agent(self, addr: str) -> dict:
        return self.agents.setdefault(addr.lower(), {
            "wealth": 1.0, "strikes": 0, "convictions": 0,
            "removed": False, "removed_round": None,
            "suspended_until": -1, "suspensions": 0, "barred_rounds": 0,
            "derate": 0.0,
            "state": "CLEAR", "recovering": False, "rec_derate": 0.0, "rec_clean": 0,
            "ever_convicted": False, "m_sum": {}, "m_n": {},
            "conviction_rounds": [], "clear_rounds": [], "state_rounds": {},
            "derated_rounds": 0, "derate_integral": 0.0, "audits": 0,
            "state_changes": [],
        })

    def ceiling_ratio(self, addr: str, declared: dict[str, float], z: float, sigma: float,
                      tau: float) -> float:
        a = self.agents.get(addr.lower())
        if not a or not a["ever_convicted"] or not declared:
            return 1.0
        num = den = 0.0
        for t, w in declared.items():
            den += w
            n = a["m_n"].get(t, 0)
            if n:
                u = a["m_sum"][t] / n + tau + z * sigma / (n ** 0.5)
                num += min(w, max(0.0, u))
            else:
                num += w
        return (num / den) if den > 0 else 1.0

    def tick_graduated(self, cfg) -> None:
        for a in self.agents.values():
            if a["state"] == "BARRED" and not a["removed"] and self.round_index >= a["suspended_until"]:
                a["state"] = "DERATED"
                a["recovering"] = True
                a["rec_derate"] = cfg.audit_rec_reentry_derate
                a["rec_clean"] = 0
                a["wealth"] = cfg.audit_rec_e0
                if (getattr(cfg, "audit_confirm_reads", 0) or 0) > 0:
                    a["c_wealth"] = cfg.audit_rec_e0
                a["state_changes"].append([self.round_index, "DERATED"])
            a["state_rounds"][a["state"]] = a["state_rounds"].get(a["state"], 0) + 1
            d = max(a.get("derate", 0.0), a["rec_derate"])
            if a["state"] != "BARRED" and d > 0.0:
                a["derated_rounds"] += 1
                a["derate_integral"] += d

    def barred(self, addr: str) -> bool:
        a = self.agents.get(addr.lower())
        return bool(a) and (a["removed"] or self.round_index < a["suspended_until"])


@dataclass(frozen=True)
class AuditRecord:

    task_id: int
    agent: str
    report_factor: float
    delta: float
    failed: bool
    penalty: float
    slash_wad: int
    slash_applied_wad: int
    detection: str = "fixed"
    targeting: str = "uniform"
    effective_a: float = 0.0
    margin: float | None = None
    e_wealth: float = 1.0
    strikes: int = 0
    enforcement_action: str = "none"
    state: str = ""
    threshold: float | None = None
    audit_n: int | None = None
    c_wealth: float | None = None
    confirm_tag: str | None = None
    confirm_gaps: tuple[float, ...] | None = None

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "agent": self.agent,
            "report_factor": self.report_factor,
            "delta": round(self.delta, 9),
            "failed": self.failed,
            "penalty": round(self.penalty, 6),
            "slash_wad": self.slash_wad,
            "slash_applied_wad": self.slash_applied_wad,
            "detection": self.detection,
            "targeting": self.targeting,
            "effective_a": round(self.effective_a, 6),
            "margin": (round(self.margin, 6) if self.margin is not None else None),
            "e_wealth": round(self.e_wealth, 6),
            "strikes": self.strikes,
            "enforcement_action": self.enforcement_action,
            **({"state": self.state} if self.state else {}),
            **({"threshold": (round(self.threshold, 9) if math.isfinite(self.threshold) else None),
                "audit_n": self.audit_n} if self.audit_n is not None else {}),
            **({"c_wealth": round(self.c_wealth, 6), "confirm_tag": self.confirm_tag,
                "confirm_gaps": [round(g, 9) for g in (self.confirm_gaps or ())]}
               if self.c_wealth is not None else {}),
        }


@dataclass(frozen=True)
class SettlementResult:
    task_id: int
    assignee: str
    success: bool
    sit_wad: int
    tx: TxOutcome | None
    skipped: bool
    reason: str | None = None
    audit: AuditRecord | None = None


class TaskSettlement:
    def __init__(self, client: SubmitterChainClient, config: EnvironmentConfig,
                 audit_state: "AuditState | None" = None) -> None:
        self.client = client
        self.config = config
        self._lam_cache: int | None = None
        self.audit_state = audit_state if audit_state is not None else AuditState()

    def wait_for_terminal(self, task_id: int) -> tuple[int, str]:
        deadline = time.monotonic() + self.config.exec_wait_sec
        while time.monotonic() < deadline:
            status = self.client.get_task_status(task_id)
            if status in TERMINAL_STATUSES:
                assignee, _ = self.client.contracts.task_manager.functions.getAssignment(task_id).call()
                return status, Web3.to_checksum_address(assignee)
            time.sleep(self.config.poll_interval_sec)
        raise TimeoutError(f"task {task_id} did not reach terminal state within {self.config.exec_wait_sec}s")

    def settle_task(self, task_id: int, *, assignee: str, success: bool) -> SettlementResult:
        required = [
            Web3.to_hex(t)
            for t in self.client.contracts.task_manager.functions.getTaskRequiredTags(task_id).call()
        ]
        KAPPA_WAD = self.config.capability_kappa_wad
        reg = self.client.contracts.agent_registry
        per_tag: list[int] = []
        total = 0
        reported_weights: dict[str, int] = {}
        for t in required:
            try:
                prof = int(reg.functions.tagWeightOf(assignee, Web3.to_bytes(hexstr=t)).call())
            except Exception:
                prof = 0
            reported_weights[t.lower()] = prof
            total += prof
            per_tag.append(min(WAD, prof + ((KAPPA_WAD * (WAD - prof)) // WAD if success else 0)))
        cap_match = (total / len(required)) / WAD if required else 1.0
        cap_wad = int(cap_match * WAD)
        sit = sit_wad_from_outcome(success=success, capability_match_wad=cap_wad, delay_penalty_wad=0)

        audit = self._maybe_audit(task_id, assignee, required, reported_weights)
        if audit is not None and audit.slash_wad > 0:
            sit, applied = self._fold_slash_into_sit(assignee, sit, audit.slash_wad)
            audit = replace(audit, slash_applied_wad=applied)

        try:
            tx = self.client.update_reputation(
                agent=assignee,
                task_id=task_id,
                sit_wad=sit,
                per_tag_observation_wad=per_tag,
            )
        except Exception as e:
            msg = str(e)
            if "ReputationAlreadyRecorded" in msg or "0xb2999213" in msg:
                return SettlementResult(
                    task_id=task_id,
                    assignee=assignee,
                    success=success,
                    sit_wad=sit,
                    tx=None,
                    skipped=True,
                    reason="already_settled",
                )
            raise

        return SettlementResult(
            task_id=task_id,
            assignee=assignee,
            success=success,
            sit_wad=sit,
            tx=tx,
            skipped=False,
            audit=audit,
        )


    def _maybe_audit(
        self, task_id: int, assignee: str, required: list[str], reported: dict[str, int]
    ) -> AuditRecord | None:
        cfg = self.config
        if cfg.audit_probability <= 0.0 or not required:
            return None
        newtag_first = bool(getattr(cfg, "audit_newtag_first", False))
        boost_from = getattr(cfg, "audit_grad_boost_from", "OBSERVATION") or "OBSERVATION"
        confirm_reads = int(getattr(cfg, "audit_confirm_reads", 0) or 0)
        if boost_from not in ("OBSERVATION", "WARNED"):
            raise ValueError(f"unknown audit_grad_boost_from: {boost_from!r}")
        if confirm_reads < 0:
            raise ValueError(f"audit_confirm_reads must be >= 0, got {confirm_reads}")
        if (newtag_first or boost_from == "WARNED" or confirm_reads) and cfg.audit_enforcement != "graduated":
            raise ValueError("audit_newtag_first, audit_grad_boost_from=WARNED and audit_confirm_reads need "
                             "graduated enforcement")
        if confirm_reads and cfg.audit_detection != "sequential":
            raise ValueError("audit_confirm_reads needs sequential detection")

        addr = assignee.lower()
        spec = (cfg.truth_map or {}).get(addr, {})
        factor = float(spec.get("report_factor", 1.0))
        true_tags = set(spec.get("true_tags") or [])
        declared_tags = set(spec.get("declared_tags") or [])

        rng = Random(f"{cfg.seed}|{task_id}|{addr}")
        eff_a = cfg.audit_probability
        margin = self.audit_state.margins.get(task_id)
        if cfg.audit_targeting == "competition_aware" and margin is not None:
            eff_a = max(0.0, min(1.0, eff_a * (0.4 + 1.6 * min(1.0, max(0.0, margin) / 0.35))))
        elif cfg.audit_targeting not in ("uniform", "competition_aware"):
            raise ValueError(f"unknown audit_targeting: {cfg.audit_targeting!r}")
        _grad = cfg.audit_enforcement == "graduated"
        if _grad:
            _st0 = self.audit_state.agent(addr)
            if confirm_reads:
                _st0.setdefault("c_wealth", 1.0)
            _state0 = _st0["state"]
            if _st0["state"] == "BARRED":
                return None
            if _st0["state"] in (("WARNED", "OBSERVATION", "DERATED") if boost_from == "WARNED"
                                 else ("OBSERVATION", "DERATED")):
                eff_a = min(1.0, eff_a * cfg.audit_grad_probe_boost)
            if newtag_first and any(_st0["m_n"].get(t.lower(), 0) == 0 for t in required
                                    if not (spec and declared_tags and t.lower() not in declared_tags)):
                eff_a = 1.0
        if rng.random() >= eff_a:
            return None

        fail_p = getattr(cfg, "audit_fail_prob", 0.0) or 0.0
        rho = getattr(cfg, "audit_noise_shared", 0.0) or 0.0
        fail_rng = Random(f"{cfg.seed}|{task_id}|{addr}|fail") if fail_p > 0.0 else None
        shared = None
        if rho > 0.0 and cfg.audit_noise > 0:
            z0 = Random(f"{cfg.seed}|{task_id}|{addr}|shared").gauss(0.0, 1.0)
            shared = math.sqrt(rho) * cfg.audit_noise * z0
            own = math.sqrt(1.0 - rho)

        excess_total = 0.0
        n_checked = 0
        j_gap = j_tag = j_true = j_rep = None
        for t in required:
            tl = t.lower()
            w_reported = reported.get(tl, 0) / WAD_F
            if spec and declared_tags and tl not in declared_tags:
                continue
            n_checked += 1
            if not spec:
                w_true = w_reported
            else:
                w_true = w_reported if tl in true_tags else 0.0
            eps = rng.gauss(0.0, cfg.audit_noise) if cfg.audit_noise > 0 else 0.0
            if shared is not None:
                eps = own * eps + shared
            if fail_rng is not None and fail_rng.random() < fail_p:
                measured = 0.0
            else:
                measured = w_true + eps
            gap = max(0.0, w_reported - measured)
            excess_total += gap
            if confirm_reads and (j_gap is None or gap > j_gap):
                j_gap, j_tag, j_true, j_rep = gap, tl, w_true, w_reported
            if cfg.audit_enforcement == "graduated":
                _s = self.audit_state.agent(addr)
                _s["m_sum"][tl] = _s["m_sum"].get(tl, 0.0) + measured
                _s["m_n"][tl] = _s["m_n"].get(tl, 0) + 1
        delta = excess_total / len(required)

        st = self.audit_state.agent(addr)
        excess_now = delta - cfg.audit_tolerance
        mode = cfg.audit_detection
        threshold = None
        confirm_tag = confirm_gaps = None
        if mode == "fixed":
            failed = delta > cfg.audit_tolerance
        elif mode == "strikes":
            if delta > cfg.audit_tolerance:
                st["strikes"] += 1
            failed = st["strikes"] >= cfg.audit_strikes_required
        elif mode == "sequential":
            st["wealth"] = max(0.0, st["wealth"] * (1.0 + cfg.audit_lambda * excess_now))
            if not confirm_reads:
                failed = st["wealth"] >= (1.0 / cfg.audit_alpha)
            else:
                confirm_gaps = ()
                if j_gap is not None and j_gap >= getattr(cfg, "audit_confirm_trigger", 0.25):
                    rr = Random(f"{cfg.seed}|{task_id}|{addr}|reread")
                    prod, gaps = 1.0, []
                    for _ in range(confirm_reads):
                        lost = fail_p > 0.0 and rr.random() < fail_p
                        noise = rr.gauss(0.0, cfg.audit_noise)
                        gap2 = max(0.0, j_rep - (0.0 if lost else j_true + noise))
                        gaps.append(gap2)
                        prod *= 1.0 + cfg.audit_lambda * (gap2 - cfg.audit_tolerance)
                    st["c_wealth"] = max(0.0, st["c_wealth"] * prod)
                    confirm_tag, confirm_gaps = j_tag, tuple(gaps)
                failed = (st["wealth"] + st["c_wealth"]) / 2.0 >= (1.0 / cfg.audit_alpha)
        elif mode == "calibrated":
            st["audits"] += 1
            threshold = calibrated_threshold(audit_sigma_for_rules(cfg), len(required), n_checked,
                                             st["audits"], cfg.audit_alpha)
            failed = delta > threshold
        elif mode == "count_sprt":
            st["audits"] += 1
            if delta > cfg.audit_tolerance:
                st["strikes"] += 1
            _p0, _a, _b = count_sprt_boundary(audit_sigma_for_rules(cfg), cfg.audit_tolerance, cfg.audit_alpha,
                                              cfg.audit_count_q1, cfg.required_tags_min,
                                              cfg.required_tags_max)
            threshold = _a + _b * st["audits"]
            failed = st["strikes"] >= threshold
        else:
            raise ValueError(f"unknown audit_detection: {mode!r}")

        _ev = (st["wealth"] + st["c_wealth"]) / 2.0 if confirm_reads else st["wealth"]
        _thr = (1.0 / cfg.audit_alpha) if cfg.audit_alpha > 0 else None
        _r = (_ev / _thr) if _thr else 0.0
        if cfg.audit_ladder and not failed:
            if _r >= cfg.audit_ladder_derate:
                _span = max(1e-9, 1.0 - cfg.audit_ladder_derate)
                st["derate"] = cfg.audit_derate_max * min(1.0, (_r - cfg.audit_ladder_derate) / _span)
            elif _r < cfg.audit_ladder_warn:
                st["derate"] = 0.0

        if _grad:
            st["audits"] += 1
            _E = _ev
            _clean = (not failed) and delta <= cfg.audit_tolerance
            if st["recovering"] and _clean:
                if st["state"] == "DERATED" and st["rec_derate"] > 0.0:
                    st["rec_derate"] *= 1.0 - cfg.audit_rec_eta
                    if st["rec_derate"] <= cfg.audit_rec_obs_derate:
                        st["rec_derate"] = 0.0
                        st["rec_clean"] = 0
                elif st["rec_derate"] == 0.0:
                    st["rec_clean"] += 1
            if _E >= cfg.audit_grad_derate_at * _thr and not failed:
                _Ed = cfg.audit_grad_derate_at * _thr
                st["derate"] = cfg.audit_derate_max * min(1.0, (_E - _Ed) / max(1e-9, _thr - _Ed))
            else:
                st["derate"] = 0.0
            if not failed:
                if st["recovering"] and st["rec_derate"] > 0.0:
                    st["state"] = "DERATED"
                elif (st["recovering"] and st["rec_derate"] == 0.0
                      and not (st["rec_clean"] >= cfg.audit_rec_k and _E < cfg.audit_grad_warn * _thr)):
                    st["state"] = "DERATED" if st["derate"] > 0.0 else "OBSERVATION"
                else:
                    if st["recovering"]:
                        st["recovering"] = False
                        st["clear_rounds"].append(self.audit_state.round_index)
                    st["state"] = ("DERATED" if _E >= cfg.audit_grad_derate_at * _thr else
                                   "OBSERVATION" if _E >= cfg.audit_grad_obs * _thr else
                                   "WARNED" if _E >= cfg.audit_grad_warn * _thr else "CLEAR")

        penalty = 0.0
        slash_wad = 0
        action = "none"
        if failed:
            excess = max(0.0, excess_now)
            if cfg.audit_penalty_basis == "delta":
                _basis = excess
            elif cfg.audit_penalty_basis == "evidence":
                _basis = _r
            else:
                raise ValueError(f"unknown audit_penalty_basis: {cfg.audit_penalty_basis!r}")
            penalty = cfg.audit_penalty_fixed + cfg.audit_penalty_slope * _basis
            if cfg.audit_reputation_slash > 0.0:
                slash_wad = int(cfg.audit_reputation_slash * excess * WAD_F)
            st["convictions"] += 1
            if cfg.audit_enforcement == "permanent":
                st["removed"] = True
                if st["removed_round"] is None:
                    st["removed_round"] = self.audit_state.round_index
                action = "removed"
            elif cfg.audit_enforcement == "reversible":
                st["suspended_until"] = self.audit_state.round_index + cfg.audit_suspend_rounds
                st["suspensions"] += 1
                st["strikes"] = 0
                st["wealth"] = 1.0
                action = "suspended"
            elif cfg.audit_enforcement == "graduated":
                st["conviction_rounds"].append(self.audit_state.round_index)
                st["ever_convicted"] = True
                st["state"] = "BARRED"
                st["recovering"] = False
                st["derate"] = 0.0
                st["rec_derate"] = 0.0
                st["rec_clean"] = 0
                if cfg.audit_graduated_recovery:
                    st["suspended_until"] = self.audit_state.round_index + cfg.audit_suspend_rounds
                    st["suspensions"] += 1
                    action = "suspended"
                else:
                    st["removed"] = True
                    if st["removed_round"] is None:
                        st["removed_round"] = self.audit_state.round_index
                    action = "removed"
            elif cfg.audit_enforcement != "monetary":
                raise ValueError(f"unknown audit_enforcement: {cfg.audit_enforcement!r}")
        if _grad and st["state"] != _state0:
            st["state_changes"].append([self.audit_state.round_index, st["state"]])
        return AuditRecord(
            task_id=task_id,
            agent=assignee,
            report_factor=factor,
            delta=delta,
            failed=failed,
            penalty=penalty,
            slash_wad=slash_wad,
            slash_applied_wad=0,
            detection=mode,
            targeting=cfg.audit_targeting,
            effective_a=eff_a,
            margin=margin,
            e_wealth=st["wealth"],
            strikes=st["strikes"],
            enforcement_action=action,
            state=(st["state"] if _grad else ""),
            threshold=threshold,
            audit_n=(st["audits"] if mode in ("calibrated", "count_sprt") else None),
            c_wealth=(st["c_wealth"] if confirm_reads else None),
            confirm_tag=confirm_tag,
            confirm_gaps=confirm_gaps,
        )

    def _fold_slash_into_sit(self, assignee: str, sit: int, slash_wad: int) -> tuple[int, int]:
        lam_wad = self._lambda_wad()
        one_minus_lambda = WAD - lam_wad
        if one_minus_lambda <= 0:
            return sit, 0
        needed = (slash_wad * WAD) // one_minus_lambda
        sit_new = max(0, sit - needed)
        applied = ((sit - sit_new) * one_minus_lambda) // WAD
        return sit_new, applied

    def _lambda_wad(self) -> int:
        if self._lam_cache is None:
            try:
                self._lam_cache = int(
                    self.client.contracts.reputation_manager.functions.LAMBDA_WAD().call()
                )
            except Exception:
                self._lam_cache = 7 * 10**17
        return self._lam_cache
