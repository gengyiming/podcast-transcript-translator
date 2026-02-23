# Podcast Transcript Translator

A Flask web tool that translates English podcast transcripts into bilingual (English-Chinese) Markdown files.

## Features

- **Multi-format parser**: Handles various transcript formats (timestamps, speaker labels, plain text)
- **Bilingual output**: Each English paragraph followed by its Chinese translation
- **Resume support**: Translation progress saved after each batch; resume after interruption
- **Real-time progress**: Server-Sent Events (SSE) for live translation progress
- **Dual API support**: OpenAI GPT-4o or Claude Sonnet

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Set your API key in .env
echo "OPENAI_API_KEY=sk-your-key" > .env
# Or for Claude: echo "ANTHROPIC_API_KEY=sk-ant-your-key" > .env

# Run
python app.py
```

Open http://localhost:5000, upload a `.txt` transcript, and download the bilingual Markdown.

## Supported Transcript Formats

- `[00:01:23] Speaker Name: text...`
- `Speaker Name [00:01:23]: text...`
- `00:01:23 Speaker Name: text...`
- `Speaker Name: text...` (no timestamp)
- Plain text paragraphs

## Output Format

```markdown
**Host:**

Welcome to the podcast.

欢迎来到播客。

---
```

## Resume After Interruption

If the server stops mid-translation, restart it and go to the History page. Click "Resume" to continue from where it left off.
