# Smart OS Doctor

Real-time Linux system observability, safe two-step process remediation, and AI-assisted diagnostics dashboard built on `/proc` kernel telemetry.

## Quick Start
- `source venv/bin/activate`
- `streamlit run dashboard/app.py`

## Viva Demo Scripts
- `python3 demo_scripts/cpu_spike.py`
- `python3 demo_scripts/ram_spike.py`
- `python3 demo_scripts/zombie_maker.py`

## Engineering Limitations
- Sub-second spikes shorter than the sampling interval (default 2s) may not be captured.
- Signalling root or other users processes requires elevated privileges (`EPERM` is safely caught).
- AI assistant is strictly advisory and never executes system actions directly.
