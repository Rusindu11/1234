# AladdinAI — BlackRock Aladdin-style Auto-Training Risk Intelligence (demo)

නිර්මාණය කර ඇති මෙම demo platform එක Aladdin වැනි institutional risk-AI workflow එකක්
**සම්පූර්ණයෙන්ම automatic** ලෙස implement කරයි — එක් එක් දෙය manual කරන්න අවශ්‍ය
නොවේ.

## ස්වයංක්‍රීය (Automatic) වැඩ මොනවාද?

| ක්‍රියාව | Automatic විස්තරය |
|---|---|
| **Data refresh** | නව trading session එකක් එළිදුම් වූ විට market history එකට දිනය එකතු වේ (auto-extend) |
| **Daily training** | එදිනෙදා **00:05**ට model දෙකක් (direction + volatility) retrain වේ; app එක restart වුවත් missed run එක catch-up වේ |
| **Bootstrap** | Model එකක් නොමැති නම් startup එකේදීම පළමු training run එක ඔබම ආරම්භ වේ |
| **Champion promotion** | නව model එක holdout AUC වැඩි නම් champion ලෙස promote වේ; නැතිනම් පැරණි model එක hold වේ |
| **AI signals** | එදිනෙදා predictions → risk-adjusted scores → constrained target weights |
| **Auto-rebalance** | දින 5කට වරක් (හෝ weight drift >6% වූ විට) portfolio එක auto-rebalance වේ, trades log වේ |
| **Stress tests** | Historical scenarios + Monte-Carlo **AI tail scenario** එකේදී automatically recompute වේ |
| **Dashboard** | Status, metrics, charts auto-refresh වේ (5–12s polling) |

## Architecture

```
app/
├── config.py       # schedule, capital, limits
├── data_engine.py  # regime-switching 5-factor synthetic market (auto-extending)
├── features.py     # 17-feature supervised panel (next-day labels)
├── trainer.py      # daily pipeline: train → evaluate → promote → save
├── portfolio.py    # signals → target weights → auto-rebalance → equity curve
├── risk.py         # VaR/CVaR, factor exposure, stress scenarios, AI tail
├── scheduler.py    # background loop: daily training + data refresh
└── main.py         # FastAPI: /api/status, /api/dashboard, /api/train
static/             # dark-terminal dashboard (Chart.js bundled locally)
```

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./run.sh            # http://localhost:8000
```

Manual training trigger (optional — everything else is automatic):
`POST /api/train`

## Note

Synthetic data + educational demo — real investment decisions සඳහා නොවේ.
