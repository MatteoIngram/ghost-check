"""The silence model: how likely is it that a company will still reply?

Mixture cure model, per stage s:
    π       = P(the company ever responds)           (1 − π = ghosting probability)
    F(t)    = log-normal CDF of response time among responders

After t days of silence the posterior probability that a response is still coming is

    P(alive | t) = π·(1 − F(t)) / ( π·(1 − F(t)) + (1 − π) )

Parameters start at stage-level priors and are updated with the user's own history by
MAP estimation: observed response times are exact observations; pending applications are
right-censored at their current silence. σ is held at the prior (too few points to fit it).
A coarse grid keeps this dependency-free and robust for tiny samples.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .stages import Stage


@dataclass(frozen=True)
class StageParams:
    pi: float           # probability of any response
    mu: float           # log-normal location (log days)
    sigma: float        # log-normal scale
    n_obs: int = 0      # observations used in the fit (0 = prior only)

    @property
    def median_days(self) -> float:
        return math.exp(self.mu)


def _prior(pi: float, median_days: float, sigma: float) -> StageParams:
    return StageParams(pi=pi, mu=math.log(median_days), sigma=sigma)


# Conservative defaults for early-career finance/tech hiring. Tune as data accumulates.
PRIORS: dict[Stage, StageParams] = {
    Stage.APPLIED: _prior(0.55, 14, 0.9),
    Stage.ASSESSMENT: _prior(0.75, 10, 0.8),
    Stage.VIDEO_INTERVIEW: _prior(0.75, 10, 0.8),
    Stage.PHONE_SCREEN: _prior(0.85, 7, 0.7),
    Stage.FIRST_ROUND: _prior(0.90, 7, 0.7),
    Stage.SECOND_ROUND: _prior(0.92, 7, 0.7),
    Stage.CASE_STUDY: _prior(0.90, 7, 0.7),
    Stage.ASSESSMENT_CENTRE: _prior(0.95, 7, 0.6),
    Stage.FINAL_ROUND: _prior(0.95, 10, 0.7),
}

PRIOR_STRENGTH = 8.0   # Beta prior on π worth ~8 pseudo-applications
MU_PRIOR_SD = 0.5      # prior sd on log-median (≈ ×1.65 either way)
MIN_T = 0.25           # days; avoids log(0)


def lognorm_cdf(t: float, mu: float, sigma: float) -> float:
    if t <= 0:
        return 0.0
    return 0.5 * (1.0 + math.erf((math.log(t) - mu) / (sigma * math.sqrt(2.0))))


def lognorm_logpdf(t: float, mu: float, sigma: float) -> float:
    t = max(t, MIN_T)
    z = (math.log(t) - mu) / sigma
    return -math.log(t * sigma * math.sqrt(2 * math.pi)) - 0.5 * z * z


def p_alive(silence_days: float, params: StageParams) -> float:
    survive = params.pi * (1.0 - lognorm_cdf(silence_days, params.mu, params.sigma))
    denom = survive + (1.0 - params.pi)
    return survive / denom if denom > 0 else 0.0


def days_until_threshold(params: StageParams, threshold: float, start: float = 0.0) -> float | None:
    """Silence (days) at which P(alive) first falls below threshold. Bisection; None if never."""
    if p_alive(start, params) < threshold:
        return start
    lo, hi = start, 730.0
    if p_alive(hi, params) >= threshold:
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        if p_alive(mid, params) < threshold:
            hi = mid
        else:
            lo = mid
    return hi


def _log_posterior(pi: float, mu: float, sigma: float, prior: StageParams,
                   obs: list[tuple[float, bool]]) -> float:
    # Beta(1 + kπ0, 1 + k(1−π0)): mode exactly at π0, and never improper near 0 or 1.
    a = 1 + PRIOR_STRENGTH * prior.pi
    b = 1 + PRIOR_STRENGTH * (1 - prior.pi)
    lp = (a - 1) * math.log(pi) + (b - 1) * math.log(1 - pi)
    lp += -0.5 * ((mu - prior.mu) / MU_PRIOR_SD) ** 2
    for t, responded in obs:
        if responded:
            lp += math.log(pi) + lognorm_logpdf(t, mu, sigma)
        else:
            surv = pi * (1 - lognorm_cdf(t, mu, sigma)) + (1 - pi)
            lp += math.log(max(surv, 1e-300))
    return lp


def fit_stage(prior: StageParams, obs: list[tuple[float, bool]]) -> StageParams:
    """MAP estimate of (π, μ) given (duration_days, responded) observations."""
    if not obs:
        return prior
    sigma = prior.sigma
    best = (-math.inf, prior.pi, prior.mu)
    pis = [i / 100 for i in range(3, 99)]
    mus = [prior.mu + (k - 40) * 0.05 for k in range(81)]   # ±2 in log-days around the prior
    for pi in pis:
        for mu in mus:
            lp = _log_posterior(pi, mu, sigma, prior, obs)
            if lp > best[0]:
                best = (lp, pi, mu)
    return StageParams(pi=best[1], mu=best[2], sigma=sigma, n_obs=len(obs))


def fit_all(observations: dict[Stage, list[tuple[float, bool]]]) -> dict[Stage, StageParams]:
    return {stage: fit_stage(prior, observations.get(stage, [])) for stage, prior in PRIORS.items()}
