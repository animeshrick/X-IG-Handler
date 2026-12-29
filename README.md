# X-IG-Handler

Reel maker for my Instagram automation (n8n).

## What it does

1. n8n asks an AI model for a reel idea and script.
2. n8n starts the GitHub Actions workflow `Render reel` in this repo.
3. The workflow makes a vertical video (1080x1920) with free, open-source tools:
   - **Kokoro** reads the script (text to speech).
   - **Pillow** draws one caption slide per scene.
   - **FFmpeg** joins slides and voice into one MP4.
4. The video is published as a release file, and n8n posts it to Instagram after approval.

No paid service and no API key is used for the video.

## Files

| File | Purpose |
|---|---|
| `render_reel.py` | Makes the video from a script |
| `requirements.txt` | Python packages |
| `.github/workflows/render-reel.yml` | The GitHub Actions workflow |

## Run it by hand

Actions tab > Render reel > Run workflow, then fill in:

- `reel_id`: any unique text, for example `test-1`
- `script_json`:

```json
{"voice":"af_heart","scenes":[{"text":"Hello from my reel maker.","caption":"Hello from my reel maker."}]}
```

The video appears under Releases as `reel-<reel_id>`.
