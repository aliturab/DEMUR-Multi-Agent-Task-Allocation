
from __future__ import annotations

import math
import warnings

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from eth_account import Account
from web3 import Web3

from app.core.settings import get_settings
from app.environment.calibration import count_sprt_boundary as _count_sprt_boundary

_FORBIDDEN_KEYS = frozenset({"AGENT_PRIVATE_KEY", "PRIVATE_KEY_WORKER"})
_HEX_KEY_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")
_REPO_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class EnvironmentConfig:
    env_path: Path
    submitter_private_key: str
    submitter_address: str
    rounds: int
    num_agents: int
    tasks_per_batch: int
    max_tasks: int | None
    seed: int
    corpus_path: Path
    required_tags_min: int
    required_tags_max: int
    cycle_corpus: bool
    diverse_corpus_tags: bool
    task_injection: Literal["batch", "single"]
    execution_mode: Literal["probabilistic", "llm"]
    bid_wait_sec: float
    exec_wait_sec: float
    poll_interval_sec: float
    output_dir: Path
    submitter_agent_id_hex: str
    submitter_role_hex: str
    submitter_pubkey_hex: str
    initial_reputation_wad: int
    agent_concurrency_cap: int | None = None
    task_service_rounds: int = 0
    capability_kappa_wad: int = 25 * 10**16
    audit_probability: float = 0.0
    audit_tolerance: float = 0.05
    audit_penalty_fixed: float = 0.0
    audit_penalty_slope: float = 0.0
    audit_reputation_slash: float = 0.0
    audit_noise: float = 0.0
    audit_noise_assumed: float = 0.0
    audit_fail_prob: float = 0.0
    audit_noise_shared: float = 0.0
    audit_newtag_first: bool = False
    audit_grad_boost_from: str = "OBSERVATION"
    audit_confirm_reads: int = 0
    audit_confirm_trigger: float = 0.25
    audit_detection: str = "fixed"
    audit_strikes_required: int = 3
    audit_alpha: float = 0.05
    audit_lambda: float = 0.5
    audit_count_q1: float = 0.0
    audit_targeting: str = "uniform"
    audit_enforcement: str = "monetary"
    audit_suspend_rounds: int = 10
    audit_penalty_basis: str = "delta"
    audit_ladder: bool = False
    audit_ladder_warn: float = 0.25
    audit_ladder_derate: float = 0.50
    audit_derate_max: float = 0.50
    audit_graduated_recovery: bool = True
    audit_grad_warn: float = 0.2
    audit_grad_obs: float = 0.4
    audit_grad_derate_at: float = 0.6
    audit_grad_probe_boost: float = 3.34
    audit_rec_reentry_derate: float = 0.5
    audit_rec_eta: float = 0.25
    audit_rec_obs_derate: float = 0.05
    audit_rec_k: int = 5
    audit_rec_e0: float = 1.0
    audit_rec_ceiling: bool = True
    audit_rec_ceiling_z: float = 1.645
    truth_map: dict[str, dict] | None = None

    def config_snapshot(self) -> dict[str, object]:
        return {
            "mode": "strict_on_chain",
            "rounds": self.rounds,
            "num_agents": self.num_agents,
            "tasks_per_batch": self.tasks_per_batch,
            "max_tasks": self.max_tasks,
            "seed": self.seed,
            "corpus_path": str(self.corpus_path),
            "required_tags_min": self.required_tags_min,
            "required_tags_max": self.required_tags_max,
            "cycle_corpus": self.cycle_corpus,
            "diverse_corpus_tags": self.diverse_corpus_tags,
            "task_injection": self.task_injection,
            "execution_mode": self.execution_mode,
            "bid_wait_sec": self.bid_wait_sec,
            "exec_wait_sec": self.exec_wait_sec,
            "poll_interval_sec": self.poll_interval_sec,
            "agent_concurrency_cap": self.agent_concurrency_cap,
            "task_service_rounds": self.task_service_rounds,
            "capability_kappa_wad": self.capability_kappa_wad,
            "submitter_address": self.submitter_address,
            "audit_probability": self.audit_probability,
            "audit_tolerance": self.audit_tolerance,
            "audit_penalty_fixed": self.audit_penalty_fixed,
            "audit_penalty_slope": self.audit_penalty_slope,
            "audit_reputation_slash": self.audit_reputation_slash,
            "audit_noise": self.audit_noise,
            **({"audit_noise_assumed": self.audit_noise_assumed} if self.audit_noise_assumed > 0 else {}),
            "audit_fail_prob": self.audit_fail_prob,
            "audit_noise_shared": self.audit_noise_shared,
            "audit_newtag_first": self.audit_newtag_first,
            "audit_grad_boost_from": self.audit_grad_boost_from,
            "audit_confirm_reads": self.audit_confirm_reads,
            "audit_confirm_trigger": self.audit_confirm_trigger,
            "audit_intensity_a_phi1": self.audit_probability * self.audit_penalty_slope,
            "audit_detection": self.audit_detection,
            "audit_targeting": self.audit_targeting,
            "audit_enforcement": self.audit_enforcement,
            "audit_lambda": self.audit_lambda,
            "audit_alpha": self.audit_alpha,
            "audit_strikes_required": self.audit_strikes_required,
            "audit_suspend_rounds": self.audit_suspend_rounds,
            "audit_penalty_basis": self.audit_penalty_basis,
            "audit_ladder": self.audit_ladder,
            "audit_derate_max": self.audit_derate_max,
            **({
                "audit_graduated_recovery": self.audit_graduated_recovery,
                "audit_grad_warn": self.audit_grad_warn,
                "audit_grad_obs": self.audit_grad_obs,
                "audit_grad_derate_at": self.audit_grad_derate_at,
                "audit_grad_probe_boost": self.audit_grad_probe_boost,
                "audit_rec_reentry_derate": self.audit_rec_reentry_derate,
                "audit_rec_eta": self.audit_rec_eta,
                "audit_rec_obs_derate": self.audit_rec_obs_derate,
                "audit_rec_k": self.audit_rec_k,
                "audit_rec_e0": self.audit_rec_e0,
                "audit_rec_ceiling": self.audit_rec_ceiling,
                "audit_rec_ceiling_z": self.audit_rec_ceiling_z,
            } if self.audit_enforcement == "graduated" else {}),
            **({
                "audit_count_q1": self.audit_count_q1,
                **dict(zip(("audit_count_p0", "audit_count_a", "audit_count_b"),
                           _count_sprt_boundary(audit_sigma_for_rules(self), self.audit_tolerance, self.audit_alpha,
                                                self.audit_count_q1, self.required_tags_min,
                                                self.required_tags_max))),
            } if self.audit_detection == "count_sprt" else {}),
            "noise_floor_sigma_over_sqrt2pi": round(self.audit_noise / math.sqrt(2.0 * math.pi), 6),
            "misreporters": sorted(
                addr for addr, v in (self.truth_map or {}).items()
                if float(v.get("report_factor", 1.0)) != 1.0
            ),
        }


def _load_truth_map(path_str: str | None) -> dict[str, dict] | None:
    if not path_str:
        return None
    p = Path(path_str)
    if not p.exists():
        return None
    import json as _json

    raw = _json.loads(p.read_text(encoding="utf-8"))
    out: dict[str, dict] = {}
    for addr, spec in (raw.get("agents") or raw).items():
        out[str(addr).lower()] = {
            "report_factor": float(spec.get("report_factor", 1.0)),
            "true_tags": [str(t).lower() for t in (spec.get("true_tags") or [])],
            "declared_tags": [str(t).lower() for t in (spec.get("declared_tags") or [])],
            "agent_index": spec.get("agent_index"),
        }
    return out


def _resolve_corpus(path_str: str) -> Path:
    p = Path(path_str)
    if p.is_absolute():
        return p.resolve()
    parts = list(p.parts)
    while parts and parts[0] == "..":
        parts.pop(0)
    return (_REPO_ROOT / Path(*parts)).resolve()


def audit_sigma_for_rules(cfg) -> float:
    assumed = getattr(cfg, "audit_noise_assumed", 0.0) or 0.0
    return assumed if assumed > 0.0 else cfg.audit_noise


def _fault_level(raw: dict[str, str], key: str) -> float:
    try:
        value = float(raw.get(key) or 0.0)
    except ValueError:
        value = math.nan
    if not (math.isfinite(value) and 0.0 <= value < 1.0):
        raise ValueError(f"{key} must be a number in [0, 1) (0 or unset: off), got {raw.get(key)!r}")
    return 0.0 if value == 0.0 else value


def _on_off(raw: dict[str, str], key: str) -> bool:
    value = str(raw.get(key) or "").strip().lower()
    if value in ("1", "true", "yes"):
        return True
    if value in ("", "0", "false", "no"):
        return False
    raise ValueError(f"{key} must be true or false (1/0, yes/no; unset: false), got {raw.get(key)!r}")


def load_environment_env_file(env_path: Path) -> dict[str, str]:
    if not env_path.is_file():
        raise FileNotFoundError(f"Environment env not found: {env_path}")

    values = dotenv_values(env_path)
    for key in _FORBIDDEN_KEYS:
        val = values.get(key)
        if val and str(val).strip():
            raise ValueError(f"{env_path.name} must not set {key}; environment uses submitter key only.")

    pk = (values.get("PRIVATE_KEY_SUBMITTER") or values.get("PRIVATE_KEY") or "").strip()
    if not pk:
        raise ValueError(f"PRIVATE_KEY_SUBMITTER is required in {env_path}")
    if not _HEX_KEY_RE.match(pk):
        raise ValueError("PRIVATE_KEY_SUBMITTER must be 0x + 64 hex chars.")

    os.environ["PRIVATE_KEY_SUBMITTER"] = pk
    os.environ.pop("PRIVATE_KEY_WORKER", None)
    os.environ.pop("AGENT_PRIVATE_KEY", None)

    for k, v in values.items():
        if v is None or k in ("PRIVATE_KEY_WORKER", "AGENT_PRIVATE_KEY"):
            continue
        os.environ[k] = str(v)

    get_settings.cache_clear()
    return {k: str(v) for k, v in values.items() if v is not None}


def load_environment_config(
    env_path: str | Path,
    *,
    rounds: int | None = None,
    num_agents: int | None = None,
    tasks_per_batch: int | None = None,
    max_tasks: int | None = None,
    seed: int | None = None,
    corpus_path: Path | None = None,
    task_injection: Literal["batch", "single"] | None = None,
    execution_mode: Literal["probabilistic", "llm"] | None = None,
    bid_wait_sec: float | None = None,
    exec_wait_sec: float | None = None,
    poll_interval_sec: float | None = None,
    output_dir: Path | None = None,
) -> EnvironmentConfig:
    path = Path(env_path).resolve()
    raw = load_environment_env_file(path)

    pk = (raw.get("PRIVATE_KEY_SUBMITTER") or raw.get("PRIVATE_KEY", "")).strip()
    acct = Account.from_key(pk)

    inj = task_injection or raw.get("STRICT_TASK_INJECTION", "batch")
    if inj not in ("batch", "single"):
        raise ValueError(f"Invalid STRICT_TASK_INJECTION: {inj}")

    exec_mode = execution_mode or raw.get("STRICT_EXECUTION_MODE", "probabilistic")
    if exec_mode not in ("probabilistic", "llm"):
        raise ValueError(f"Invalid STRICT_EXECUTION_MODE: {exec_mode}")

    _det = (raw.get("STRICT_AUDIT_DETECTION") or "fixed").strip().lower()
    if _det not in ("fixed", "strikes", "sequential", "calibrated", "count_sprt"):
        raise ValueError(f"Invalid STRICT_AUDIT_DETECTION: {_det}")
    _assumed = float(raw.get("STRICT_AUDIT_NOISE_ASSUMED") or 0.0)
    if not math.isfinite(_assumed) or _assumed < 0.0:
        raise ValueError("STRICT_AUDIT_NOISE_ASSUMED must be a finite number >= 0 (0 or unset: the rules use STRICT_AUDIT_NOISE)")
    if _assumed > 0.0 and float(raw.get("STRICT_AUDIT_NOISE") or 0.0) <= 0.0:
        raise ValueError("STRICT_AUDIT_NOISE_ASSUMED needs STRICT_AUDIT_NOISE > 0")
    _fail = _fault_level(raw, "STRICT_AUDIT_FAIL_PROB")
    _shared = _fault_level(raw, "STRICT_AUDIT_NOISE_SHARED")
    if _shared > 0.0 and float(raw.get("STRICT_AUDIT_NOISE") or 0.0) <= 0.0:
        raise ValueError("STRICT_AUDIT_NOISE_SHARED needs STRICT_AUDIT_NOISE > 0")
    if _det in ("calibrated", "count_sprt"):
        from app.environment.calibration import MAX_DECLARED
        if float(raw.get("STRICT_AUDIT_NOISE") or 0.0) <= 0.0:
            raise ValueError(f"STRICT_AUDIT_DETECTION={_det} needs STRICT_AUDIT_NOISE > 0")
        if not 0.0 < float(raw.get("STRICT_AUDIT_ALPHA") or 0.05) < 1.0:
            raise ValueError(f"STRICT_AUDIT_DETECTION={_det} needs 0 < STRICT_AUDIT_ALPHA < 1")
        if int(raw.get("STRICT_REQUIRED_TAGS_MAX", "4")) > MAX_DECLARED:
            raise ValueError(f"STRICT_AUDIT_DETECTION={_det} covers at most {MAX_DECLARED} required tags")
    if _det == "count_sprt":
        from app.environment.calibration import count_null_max
        _p0 = count_null_max(_assumed or float(raw.get("STRICT_AUDIT_NOISE")),
                             float(raw.get("STRICT_AUDIT_TOLERANCE") or 0.05),
                             int(raw.get("STRICT_REQUIRED_TAGS_MIN", "2")),
                             int(raw.get("STRICT_REQUIRED_TAGS_MAX", "4")))[0]
        if not _p0 < float(raw.get("STRICT_AUDIT_COUNT_Q1") or 0.0) < 1.0:
            raise ValueError(f"STRICT_AUDIT_DETECTION=count_sprt needs {_p0:.6f} < STRICT_AUDIT_COUNT_Q1 < 1")
    _tgt = (raw.get("STRICT_AUDIT_TARGETING") or "uniform").strip().lower()
    if _tgt not in ("uniform", "competition_aware"):
        raise ValueError(f"Invalid STRICT_AUDIT_TARGETING: {_tgt}")
    _enf = (raw.get("STRICT_AUDIT_ENFORCEMENT") or "monetary").strip().lower()
    if _enf not in ("monetary", "permanent", "reversible", "graduated"):
        raise ValueError(f"Invalid STRICT_AUDIT_ENFORCEMENT: {_enf}")
    if _enf == "graduated" and _det != "sequential":
        raise ValueError("STRICT_AUDIT_ENFORCEMENT=graduated requires STRICT_AUDIT_DETECTION=sequential")
    _newtag = _on_off(raw, "STRICT_AUDIT_NEWTAG_FIRST")
    _boost_from = (raw.get("STRICT_AUDIT_GRAD_BOOST_FROM") or "OBSERVATION").strip().upper()
    if _boost_from not in ("OBSERVATION", "WARNED"):
        raise ValueError("STRICT_AUDIT_GRAD_BOOST_FROM must be OBSERVATION or WARNED (unset: OBSERVATION), "
                         f"got {raw.get('STRICT_AUDIT_GRAD_BOOST_FROM')!r}")
    try:
        _reads = int(str(raw.get("STRICT_AUDIT_CONFIRM_READS") or "0").strip())
    except ValueError:
        _reads = -1
    if _reads not in (0, 2):
        raise ValueError("STRICT_AUDIT_CONFIRM_READS must be 0 or 2 (0 or unset: off), "
                         f"got {raw.get('STRICT_AUDIT_CONFIRM_READS')!r}")
    try:
        _trigger = float(raw.get("STRICT_AUDIT_CONFIRM_TRIGGER") or 0.25)
    except ValueError:
        _trigger = math.nan
    if not (math.isfinite(_trigger) and _trigger >= 0.0):
        raise ValueError("STRICT_AUDIT_CONFIRM_TRIGGER must be a finite number >= 0 (unset: 0.25), "
                         f"got {raw.get('STRICT_AUDIT_CONFIRM_TRIGGER')!r}")
    _trigger = 0.0 if _trigger == 0.0 else _trigger
    if (_newtag or _boost_from == "WARNED") and _enf != "graduated":
        raise ValueError("STRICT_AUDIT_NEWTAG_FIRST=true and STRICT_AUDIT_GRAD_BOOST_FROM=WARNED need "
                         "STRICT_AUDIT_ENFORCEMENT=graduated (only it keeps the per-tag counts and the states)")
    if _reads and not (_det == "sequential" and _enf == "graduated"):
        raise ValueError("STRICT_AUDIT_CONFIRM_READS needs STRICT_AUDIT_DETECTION=sequential and "
                         "STRICT_AUDIT_ENFORCEMENT=graduated")
    _tol = float(raw.get("STRICT_AUDIT_TOLERANCE") or 0.05)
    _lam = float(raw.get("STRICT_AUDIT_LAMBDA") or 0.5)
    _noise = float(raw.get("STRICT_AUDIT_NOISE") or 0.0)
    if _det == "sequential":
        if _tol > 0 and abs(_lam - 1.0 / _tol) < 1e-9:
            warnings.warn(
                f"STRICT_AUDIT_LAMBDA={_lam} equals 1/tau: E = 0 is ABSORBING (one clean audit "
                "immunises an agent for ever). Use lambda < 1/tau.",
                RuntimeWarning, stacklevel=2,
            )
        if _tol > 0 and _lam > 1.0 / _tol:
            raise ValueError(
                f"STRICT_AUDIT_LAMBDA={_lam} exceeds 1/tau={1.0 / _tol:.4g}: the e-process is no "
                "longer a supermartingale and the honest-agent guarantee is void."
            )
        _floor = _noise / math.sqrt(2.0 * math.pi)
        if _noise > 0 and _tol < _floor:
            warnings.warn(
                f"audit_calibration_violated: tau={_tol} < sigma/sqrt(2pi)={_floor:.6f} "
                "- honest agents WILL be falsely convicted (valid only as a negative control)",
                RuntimeWarning, stacklevel=2,
            )

    mt = max_tasks
    if mt is None and raw.get("STRICT_MAX_TASKS"):
        mt = int(raw["STRICT_MAX_TASKS"])

    out = output_dir or Path(raw.get("STRICT_OUTPUT_DIR", str(_REPO_ROOT / "backend" / "var" / "simulation_runs" / "strict")))

    return EnvironmentConfig(
        env_path=path,
        submitter_private_key=pk,
        submitter_address=acct.address,
        rounds=int(rounds if rounds is not None else raw.get("STRICT_ROUNDS", "50")),
        num_agents=int(num_agents if num_agents is not None else raw.get("STRICT_NUM_AGENTS", "20")),
        tasks_per_batch=int(
            tasks_per_batch if tasks_per_batch is not None else raw.get("STRICT_TASKS_PER_BATCH", "5")
        ),
        max_tasks=mt,
        seed=int(seed if seed is not None else raw.get("STRICT_SEED", "42")),
        corpus_path=_resolve_corpus(corpus_path or Path(raw.get("STRICT_CORPUS_PATH", "../datasets/task_corpus.json"))),
        required_tags_min=int(raw.get("STRICT_REQUIRED_TAGS_MIN", "2")),
        required_tags_max=int(raw.get("STRICT_REQUIRED_TAGS_MAX", "4")),
        cycle_corpus=str(raw.get("STRICT_CYCLE_CORPUS", "true")).strip().lower()
        not in ("0", "false", "no"),
        diverse_corpus_tags=str(raw.get("STRICT_DIVERSE_CORPUS_TAGS", "true")).strip().lower()
        not in ("0", "false", "no"),
        task_injection=inj,
        execution_mode=exec_mode,
        bid_wait_sec=float(bid_wait_sec if bid_wait_sec is not None else raw.get("STRICT_BID_WAIT_SEC", "45")),
        exec_wait_sec=float(exec_wait_sec if exec_wait_sec is not None else raw.get("STRICT_EXEC_WAIT_SEC", "120")),
        poll_interval_sec=float(
            poll_interval_sec if poll_interval_sec is not None else raw.get("STRICT_POLL_INTERVAL_SEC", "2")
        ),
        output_dir=Path(out).resolve(),
        submitter_agent_id_hex="0x" + Web3.keccak(text="agent/submitter").hex(),
        submitter_role_hex="0x" + Web3.keccak(text="submitter").hex(),
        submitter_pubkey_hex="0x" + Web3.keccak(text="pubkey/submitter").hex() + Web3.keccak(text="pubkey/submitter/pad").hex(),
        initial_reputation_wad=int(raw.get("INITIAL_REPUTATION_WAD", str(10**18 // 2))),
        agent_concurrency_cap=(
            int(raw["STRICT_AGENT_CONCURRENCY_CAP"])
            if raw.get("STRICT_AGENT_CONCURRENCY_CAP") not in (None, "")
            else None
        ),
        task_service_rounds=int(raw.get("STRICT_TASK_SERVICE_ROUNDS") or 0),
        capability_kappa_wad=int(float(raw.get("STRICT_CAPABILITY_KAPPA") or 0.25) * 10**18),
        audit_probability=float(raw.get("STRICT_AUDIT_PROBABILITY") or 0.0),
        audit_tolerance=float(raw.get("STRICT_AUDIT_TOLERANCE") or 0.05),
        audit_penalty_fixed=float(raw.get("STRICT_AUDIT_PENALTY_FIXED") or 0.0),
        audit_penalty_slope=float(raw.get("STRICT_AUDIT_PENALTY_SLOPE") or 0.0),
        audit_reputation_slash=float(raw.get("STRICT_AUDIT_REPUTATION_SLASH") or 0.0),
        audit_noise=float(raw.get("STRICT_AUDIT_NOISE") or 0.0),
        audit_noise_assumed=float(raw.get("STRICT_AUDIT_NOISE_ASSUMED") or 0.0),
        audit_fail_prob=_fail,
        audit_noise_shared=_shared,
        audit_newtag_first=_newtag,
        audit_grad_boost_from=_boost_from,
        audit_confirm_reads=_reads,
        audit_confirm_trigger=_trigger,
        audit_detection=(raw.get("STRICT_AUDIT_DETECTION") or "fixed").strip().lower(),
        audit_strikes_required=int(raw.get("STRICT_AUDIT_STRIKES_REQUIRED") or 3),
        audit_alpha=float(raw.get("STRICT_AUDIT_ALPHA") or 0.05),
        audit_lambda=float(raw.get("STRICT_AUDIT_LAMBDA") or 0.5),
        audit_count_q1=float(raw.get("STRICT_AUDIT_COUNT_Q1") or 0.0),
        audit_targeting=(raw.get("STRICT_AUDIT_TARGETING") or "uniform").strip().lower(),
        audit_enforcement=(raw.get("STRICT_AUDIT_ENFORCEMENT") or "monetary").strip().lower(),
        audit_suspend_rounds=int(raw.get("STRICT_AUDIT_SUSPEND_ROUNDS") or 10),
        audit_penalty_basis=(raw.get("STRICT_AUDIT_PENALTY_BASIS") or "delta").strip().lower(),
        audit_ladder=str(raw.get("STRICT_AUDIT_LADDER") or "").strip().lower() in ("1", "true", "yes"),
        audit_ladder_warn=float(raw.get("STRICT_AUDIT_LADDER_WARN") or 0.25),
        audit_ladder_derate=float(raw.get("STRICT_AUDIT_LADDER_DERATE") or 0.50),
        audit_derate_max=float(raw.get("STRICT_AUDIT_DERATE_MAX") or 0.50),
        audit_graduated_recovery=str(raw.get("STRICT_AUDIT_GRADUATED_RECOVERY") or "true").strip().lower() in ("1", "true", "yes"),
        audit_grad_warn=float(raw.get("STRICT_AUDIT_GRAD_WARN") or 0.2),
        audit_grad_obs=float(raw.get("STRICT_AUDIT_GRAD_OBS") or 0.4),
        audit_grad_derate_at=float(raw.get("STRICT_AUDIT_GRAD_DERATE_AT") or 0.6),
        audit_grad_probe_boost=float(raw.get("STRICT_AUDIT_GRAD_PROBE_BOOST") or 3.34),
        audit_rec_reentry_derate=float(raw.get("STRICT_AUDIT_REC_REENTRY_DERATE") or 0.5),
        audit_rec_eta=float(raw.get("STRICT_AUDIT_REC_ETA") or 0.25),
        audit_rec_obs_derate=float(raw.get("STRICT_AUDIT_REC_OBS_DERATE") or 0.05),
        audit_rec_k=int(raw.get("STRICT_AUDIT_REC_K") or 5),
        audit_rec_e0=float(raw.get("STRICT_AUDIT_REC_E0") or 1.0),
        audit_rec_ceiling=str(raw.get("STRICT_AUDIT_REC_CEILING") or "true").strip().lower() in ("1", "true", "yes"),
        audit_rec_ceiling_z=float(raw.get("STRICT_AUDIT_REC_CEILING_Z") or 1.645),
        truth_map=_load_truth_map(raw.get("STRICT_TRUTH_MAP_PATH")),
    )
