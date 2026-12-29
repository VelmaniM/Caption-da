# Caption-da

AI-powered video captioning, Tanglish/multilingual transcription, Auto-Trim, Enhance, and MP4/SRT export studio.

## Architecture

- **Frontend (Vercel)**: Static site built into `public/` via `scripts/build-vercel.sh` (`vercel.json`). Set `API_BASE_URL` in Vercel to point at your live Render backend URL.
- **Backend (Render)**: Dockerized FastAPI + FFmpeg service (`Dockerfile`, `render.yaml`). Handles video uploads, Gemini transcription, FFmpeg Auto-Trim / Enhance / MP4 rendering, and SSE progress streaming.

## Environment Variables

### Backend (Render)
| Variable | Required | Description |
|---|---|---|
| `GEMINI_API_KEY` | Yes (for cloud AI captions) | Google Gemini API key |
| `ALLOWED_ORIGINS` | Recommended | Comma-separated allowed CORS origins (e.g. `https://caption-da.vercel.app`) or `*` |
| `GROQ_API_KEY` | Optional | Fallback Whisper transcription key |
| `OPENAI_API_KEY` | Optional | Fallback OpenAI Whisper key |

### Frontend (Vercel)
| Variable | Required | Description |
|---|---|---|
| `API_BASE_URL` | Yes | Live Render backend URL without trailing slash (e.g. `https://caption-da-api.onrender.com`) |

## Local Development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-local.txt
cp .env.example .env  # fill in GEMINI_API_KEY
./start.sh
```
