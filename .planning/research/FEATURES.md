# Feature Research

**Domain:** LLM-powered multi-agent trading harness (crypto + equities)
**Researched:** 2026-05-02
**Confidence:** HIGH (cross-referenced academic papers, open-source frameworks, industry sources)

---

## Feature Landscape

### Table Stakes (Users Expect These)

Features any serious trading harness must have. Missing these makes the harness feel like a toy.

| Feature | Why Expected | Complexity | Notes |
|---------|--------------|------------|-------|
| Agent decision loop | The core function: observe market state, reason, output structured action | MEDIUM | Standard LLM tool-use pattern; needs timeout budget and retry limits |
| Structured order output | Agents must emit typed, validated trade instructions (symbol, side, qty, order type) | LOW | Pydantic model; downstream broker adapter validates before touching money |
| Paper trading mode | Test agent behavior without real capital; should be identical code path to live | LOW | Alpaca and most broker APIs expose paper endpoints natively |
| Live trading bridge | Abstraction layer over broker APIs (Alpaca for equities, exchange SDK for crypto) | MEDIUM | Unified interface hides broker quirks; v1 can target one broker per market |
| Position tracking | Harness must know current holdings to reason about risk and avoid duplicate entries | LOW | In-memory + persisted state; source of truth is broker, not agent |
| Hard kill switch | Emergency halt that cancels all open orders and optionally flattens positions | LOW | File-based or HTTP toggle; non-negotiable for any system touching real money |
| Max position size limit | Hard cap on size per trade (e.g., 2% of account equity) | LOW | Enforced in risk layer before order dispatch, not by agent prompt |
| Daily loss limit | Halt all trading when daily P&L exceeds a negative threshold | LOW | Account for both realized and unrealized; auto-halt, not just alert |
| Max drawdown circuit breaker | Stop-loss at portfolio level; shuts agent down when total drawdown exceeds threshold | LOW | Separate from individual stop-losses; portfolio-level guardian |
| Per-position stop-loss | Automatic exit instruction when individual position breaches loss threshold | MEDIUM | Either sent as a bracket order or polled by harness |
| OHLCV data ingestion | Price and volume feed for both crypto and equities | MEDIUM | Needs unified abstraction: polygon.io/yfinance for equities, exchange WS for crypto |
| News/sentiment signal ingestion | Text data that LLM agents actually use as primary signal | MEDIUM | RSS, news APIs (NewsAPI, Benzinga), or social data; timestamped precisely |
| Agent reasoning log | Persist what the agent thought, what data it saw, and what it decided | MEDIUM | Structured JSON per decision cycle; queryable after the fact |
| Basic observability dashboard | View current positions, recent decisions, and agent reasoning in near-real-time | MEDIUM | Could start as a CLI or simple web page; blocking for real-money operation |
| Config-driven agent parameters | Risk limits, position sizing, watchlist, and model selection in config — not hardcoded | LOW | YAML or TOML; env overrides for secrets |

### Differentiators (LLM-Specific Competitive Advantage)

Features that distinguish this from a traditional algo trading system and where LLMs add genuine value.

| Feature | Value Proposition | Complexity | Notes |
|---------|-------------------|------------|-------|
| Multi-agent analyst team | Specialized agents (fundamental, technical, sentiment, macro) each analyze signal in their domain; a synthesis agent or trader agent receives their reports | HIGH | TradingAgents and FinCon both validate this pattern; reduces single-agent hallucination risk |
| Bull/bear debate protocol | Two researcher agents take opposing sides on a trade thesis; structured debate before execution | MEDIUM | Reduces sycophancy and overconfidence; TradingAgents demonstrates this in practice |
| Hierarchical coordination (analyst → manager) | Analysts produce reports; manager/trader agent makes final call; risk team can veto | MEDIUM | FinCon's manager-analyst structure outperforms peer-to-peer comms in benchmarks |
| Agent memory with reflection | Layered memory: short-term (current context), episodic (recent trades and outcomes), long-term (beliefs about instruments), reflection (self-critique loop after each session) | HIGH | FinMem proves layered memory improves performance; reflection loop prevents repeating mistakes |
| Reasoning trace per decision | Full chain-of-thought captured alongside the final trade action; linked to positions and P&L | MEDIUM | Lets you ask "why did it do that?" after a loss; unique to LLM-based systems |
| Narrative signal processing | Agent ingests unstructured news, earnings call transcripts, regulatory filings, analyst reports — not just numerical features | MEDIUM | Core LLM advantage over traditional algos; needs careful timestamp discipline |
| Agent persona / risk profile | Different trader agents can have different configured risk tolerances (aggressive, conservative, neutral) creating ensemble diversity | LOW | Prompt-level configuration; TradingAgents implements varied risk profiles across trader agents |
| Inter-agent shared scratchpad | Agents publish structured summaries to a shared context window; others can read and respond without full message history explosion | MEDIUM | Reduces token cost vs. full peer-to-peer; structured documents rather than raw chat |
| Human-in-the-loop gate | Approval checkpoint before trades above a size threshold; integrates into the agent decision graph | LOW | LangGraph supports this natively; critical during early live testing |
| Cross-agent consensus threshold | Require N-of-M analyst agents to agree before trader agent acts; configurable confidence gate | MEDIUM | Reduces false positives; configurable per-market or per-instrument |
| Post-trade reflection loop | After each session, a reflection agent reviews what worked, what failed, and updates beliefs or prompts | HIGH | Closes the learning loop without fine-tuning; FinMem validates the concept |

### Anti-Features (Commonly Requested, Often Problematic)

Build these in v1 and you will waste months and take on disproportionate risk.

| Feature | Why Requested | Why Problematic | Alternative |
|---------|---------------|-----------------|-------------|
| HFT / sub-second execution | "AI should react faster than humans" | LLM inference latency is 1-10 seconds; competing on speed against dedicated HFT infrastructure is structurally impossible. LLMs add value at the minute-to-hour horizon, not milliseconds | Design for 5-minute to daily decision cadence where reasoning quality matters more than speed |
| Short selling | "Need to profit in down markets" | Short positions have theoretically unlimited downside. The risk model complexity (margin, borrow costs, forced buy-ins) is disproportionate for v1. Agent reasoning about short risk is unreliable without extensive guardrails | Build long-only first; add short selling only after risk infrastructure is proven |
| Options trading | "Leverage and hedging" | Introduces Greeks, expiry management, IV surface reasoning, and complex P&L calculations that require a much more sophisticated risk model than equities/crypto longs | Out of scope for v1; consider after the core harness is mature |
| Autonomous self-modification | "Agent improves its own prompts" | Prompt self-modification without human review creates unpredictable behavioral drift; hard to audit why the system changed behavior | Use reflection loops to surface improvement suggestions to a human; apply changes deliberately |
| Fully automated live trading with no human review | "Set it and forget it" | Even professional algo shops have circuit breakers and human oversight. LLM agents can hallucinate trade ideas, confuse timestamps, or enter runaway retry loops that generate rapid-fire bad orders | Require human-in-the-loop gate for live trading until confidence in agent behavior is established over many cycles |
| Real-time everything (streaming P&L, sub-minute news) | "Always up to date" | Streaming infra adds significant engineering complexity with marginal value for an LLM agent whose decision horizon is minutes-to-days | Poll at decision cadence (e.g., every 5 minutes); streaming data only for the market feed itself |
| Overly rich UI / web dashboard in v1 | "Need to see everything" | Building a full web UI before agent behavior is proven wastes time on infrastructure that may be thrown away as the observability needs become clear | CLI or structured JSON log files first; add UI after you know what you actually need to see |
| Exhaustive backtesting with LLM-generated signals | "Prove it works before going live" | LLMs trained on internet data have memorized historical financial events, making backtests unreliable (lookahead bias is structural, not just a bug). Beautiful backtests from LLM agents are a warning sign, not a green light | Use backtests to validate risk mechanics and data pipeline, not to measure LLM signal quality. Use out-of-sample forward testing (paper trading) as the real signal quality check |
| Multi-LLM provider auto-switching | "Use the best model for each task" | Provider abstraction that routes dynamically adds integration complexity and inconsistent output format handling without clear v1 value | Pin to one LLM provider for v1; abstract the interface so switching is possible later |

---

## Feature Dependencies

```
[Market data feed (OHLCV + news)]
    └──required by──> [Agent decision loop]
                          └──required by──> [Multi-agent analyst team]
                          └──required by──> [Bull/bear debate protocol]
                          └──required by──> [Agent reasoning log]

[Agent decision loop]
    └──required by──> [Structured order output]
                          └──required by──> [Live trading bridge / Paper trading mode]

[Position tracking]
    └──required by──> [Max position size limit]
    └──required by──> [Per-position stop-loss]
    └──required by──> [Daily loss limit]
    └──required by──> [Max drawdown circuit breaker]

[Risk layer (position limits + circuit breakers)]
    └──required by──> [Live trading bridge]
    (risk checks must run before any order reaches broker)

[Agent reasoning log]
    └──enables──> [Post-trade reflection loop]
    └──enables──> [Reasoning trace per decision]
    └──enables──> [Basic observability dashboard]

[Agent memory with reflection]
    └──requires──> [Agent reasoning log]  (needs past decisions to reflect on)
    └──enhances──> [Multi-agent analyst team]

[Human-in-the-loop gate]
    └──requires──> [Structured order output]
    └──conflicts with──> [Fully automated live trading]
```

### Dependency Notes

- **Risk layer requires position tracking:** You cannot enforce size limits without knowing current exposure. Position tracking must exist and be correct before live trading is allowed.
- **Multi-agent team requires single-agent loop first:** Get one agent producing reliable structured output before adding coordination overhead. The single-agent loop is v1; coordination is v1.x.
- **Reflection loop requires reasoning log:** Post-trade reflection reads the decision log. The log must be structured and queryable, not just stdout.
- **Backtesting conflicts with LLM signal quality measurement:** Backtesting infra is useful for risk mechanics validation only. Do not use it to evaluate whether LLM reasoning "works" — lookahead bias from LLM training data contaminates any historical evaluation predating the LLM's training cutoff.

---

## MVP Definition

### Launch With (v1)

The minimum to safely run one agent on real (small) capital and observe its behavior.

- [ ] Market data pipeline (OHLCV + news, both crypto and equities) — agents need data to reason over
- [ ] Single LLM agent decision loop with timeout, retry limits, and structured output — the core function
- [ ] Structured order model (Pydantic) validated before dispatch — prevents malformed orders reaching broker
- [ ] Paper trading mode via broker API — required before any live capital is touched
- [ ] Risk layer: hard position size cap, daily loss limit, max drawdown circuit breaker, kill switch — non-negotiable for real money
- [ ] Live trading bridge to at least one broker (Alpaca recommended: supports both equities and crypto, has native paper trading)
- [ ] Position tracking (in-memory + persisted) — source of truth for risk calculations
- [ ] Agent reasoning log (structured JSON per cycle) — you must be able to audit what the agent did and why
- [ ] Config-driven parameters (watchlist, risk limits, model, cadence) — nothing hardcoded

### Add After Validation (v1.x)

Add once the single-agent loop has run for several weeks on paper and then live with small size.

- [ ] Multi-agent analyst team (fundamental, technical, sentiment) — add after single-agent behavior is understood; trigger: single-agent decisions feel uninformed about certain signal types
- [ ] Bull/bear debate protocol — trigger: agent overconfidence visible in reasoning logs
- [ ] Per-position stop-loss orders — trigger: moving to larger position sizes where manual monitoring is insufficient
- [ ] Human-in-the-loop approval gate — trigger: before increasing position size limits above a comfort threshold
- [ ] Basic observability UI (CLI or simple web page) — trigger: JSON log browsing becomes too slow for daily review
- [ ] Agent memory with episodic recall — trigger: agent clearly repeating the same mistakes across sessions

### Future Consideration (v2+)

Defer until v1 is proven and you understand the actual bottlenecks.

- [ ] Hierarchical multi-agent coordination (manager-analyst pattern) — complex orchestration; only worthwhile after analyst team is validated
- [ ] Post-trade reflection loop with belief updates — requires a mature reasoning log and repeated cycles to have enough signal
- [ ] Cross-asset portfolio management (coordinating positions across crypto and equities together) — significant risk model complexity
- [ ] Second broker integration (IBKR for options/futures later) — not needed until asset class expansion is planned
- [ ] Fine-grained backtesting with synthetic LLM-safe data — specialized problem; only valuable after live performance patterns are understood

---

## Feature Prioritization Matrix

| Feature | User Value | Implementation Cost | Priority |
|---------|------------|---------------------|----------|
| Agent decision loop | HIGH | MEDIUM | P1 |
| Risk layer (limits + kill switch) | HIGH | LOW | P1 |
| Paper trading mode | HIGH | LOW | P1 |
| Structured order output + broker bridge | HIGH | MEDIUM | P1 |
| Market data pipeline | HIGH | MEDIUM | P1 |
| Agent reasoning log | HIGH | MEDIUM | P1 |
| Config-driven parameters | HIGH | LOW | P1 |
| Position tracking | HIGH | LOW | P1 |
| Multi-agent analyst team | HIGH | HIGH | P2 |
| Bull/bear debate protocol | MEDIUM | MEDIUM | P2 |
| Human-in-the-loop gate | HIGH | LOW | P2 |
| Agent memory with reflection | HIGH | HIGH | P2 |
| Observability UI | MEDIUM | MEDIUM | P2 |
| Post-trade reflection loop | MEDIUM | HIGH | P3 |
| Hierarchical coordination | MEDIUM | HIGH | P3 |
| Cross-asset portfolio management | MEDIUM | HIGH | P3 |

**Priority key:**
- P1: Must have for launch (v1)
- P2: Should have, add when possible (v1.x after validation)
- P3: Nice to have, future consideration (v2+)

---

## Competitor Feature Analysis

| Feature | TradingAgents (open source) | FinCon (research) | FinMem (research) | Our Approach |
|---------|-----------------------------|--------------------|---------------------|--------------|
| Agent roles | 7 specialized (fundamentals, sentiment, news, technical, researcher x2, trader, risk mgr) | Manager + 7 analysts (textual x3, audio, data analysis, stock selection) + risk control | Single agent with layered memory and character profile | Start single-agent; expand to analyst team after validation |
| Coordination pattern | Structured debate (bull vs bear), then trader synthesis | Manager-analyst hierarchy; analyst agents report up; manager decides | Single-agent reflection loop | Hierarchical for v1.x; single loop for v1 |
| Risk management | Dedicated risk manager agent (soft guardrails via LLM reasoning) | Risk-control component with self-critiquing mechanism | Character-based risk profile in prompt | Hard-coded guardrails in code, not in LLM prompt — LLM reasoning is not reliable for safety-critical limits |
| Memory | Decision log + checkpoint resume | Conceptualized beliefs as verbal reinforcement | Layered memory (working, short-term, long-term, reflection) | Reasoning log in v1; episodic memory in v1.x |
| Observability | Interactive CLI showing agent progress in real-time | Not described | Not described | Structured JSON log in v1; UI in v1.x |
| Backtesting | Custom simulation environment | Research environment only | Custom simulation with historical data | Use for risk mechanics validation only; not for LLM signal quality claims |
| Broker integration | Data from yfinance/FinnHub (no live trading bridge) | Research only | Research only | Alpaca as primary broker; paper trading on day 1 |
| Markets | US equities focused | US equities, some Chinese stocks | US equities | Both crypto and equities from v1 |

---

## Sources

- TradingAgents framework: https://github.com/TauricResearch/TradingAgents and https://arxiv.org/abs/2412.20138
- FinCon architecture: https://arxiv.org/html/2407.06567v3 (NeurIPS 2024)
- FinMem layered memory: https://arxiv.org/abs/2311.13743
- LLM trading agent survey: https://arxiv.org/html/2408.06361v2
- Lookahead bias in LLM backtesting: https://arxiv.org/html/2512.23847v1 and https://github.com/HKUDS/AI-Trader/issues/76
- TradeTrap reliability study: https://arxiv.org/pdf/2512.02261
- Risk management in algo trading: https://questdb.com/glossary/algorithmic-risk-controls/ and https://3commas.io/blog/ai-trading-bot-risk-management-guide-2025
- LLM agent failure modes: https://dev.to/frank_brsrk/why-llm-agents-fail-four-mechanisms-of-cognitive-decay-and-the-reasoning-harness-layer-3148
- LLM observability patterns: https://medium.com/@arpitchaukiyal/llm-observability-for-multi-agent-systems-part-1-tracing-and-logging-what-actually-happened-c11170cd70f9
- Agent harness risk limits: https://www.vpsforextrader.com/blog/autonomous-trading-agents/
- Alpaca paper trading: https://docs.alpaca.markets/docs/paper-trading
- DigitalOcean TradingAgents guide: https://www.digitalocean.com/resources/articles/tradingagents-llm-framework

---
*Feature research for: LLM multi-agent trading harness (Python, crypto + equities)*
*Researched: 2026-05-02*
