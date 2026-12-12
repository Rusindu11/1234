# AI integration roadmap and source register

This is the source register for the multimodal/chat upgrade request. These links
are **references, not installed model backends**. Repository code has not been
cloned, executed, or mixed into training data. Topic pages are discovery indexes,
not finite datasets. A generic server-side Replicate adapter is included for
configured image/video models. Before adding repositories or hosted models,
review licenses, dependencies, data provenance, provider terms, secret handling,
and tool permissions.

## Text, context, and training-data research

- [Google Research datasets](https://github.com/google-research-datasets) — dataset discovery; each dataset needs its own license/provenance review.
- [Claude system-prompt collection](https://github.com/KalarisLabs/claude-systems-prompts) — not adopted as training data. Prompt dumps can contain provider-specific instructions and are not a substitute for licensed, instruction-tuning conversations.
- [AI topic](https://github.com/topics/ai) and [artificial-intelligence topic](https://github.com/topics/artificial-intelligence) — broad discovery pages, not a bounded set of sources.
- [Context Mode](https://github.com/mksglu/context-mode) — reference for context management; not installed.

## Image generation

- [Image-generation AI topic](https://github.com/topics/image-generation-ai), [Nano Banana topic](https://github.com/topics/nano-banana-ai), and [Sora/video topic](https://github.com/topics/sora-video-ai) — discovery indexes.
- [Nano-Banana-3-API](https://github.com/Anil-matcha/Nano-Banana-3-API) and [Free Nano Banana Pro API](https://github.com/SnapGenAI/Free-Nano-Banana-Pro-API-Ultimate-AI-Image-Generator) — user-provided API examples; not adopted or called. Use only an authorized provider endpoint, keep keys server-side, and verify terms before integration.

## Video generation

- [StoryGen Atelier](https://github.com/0xsline/StoryGen-Atelier)
- [Agnes video generator (lcy362)](https://github.com/lcy362/agnes-video-generator)
- [Agnes video generator (j-reach)](https://github.com/j-reach/agnes-video-generator)
- [AI Faceless Video Generator](https://github.com/SamurAIGPT/AI-Faceless-Video-Generator)
- [Hypit](https://github.com/hypit-ai/hypit)
- [Hyperframes](https://github.com/heygen-com/hyperframes)

These are candidates for a later adapter review. The current environment does not
have a video model runtime, GPU, or configured provider, so the UI reports video
generation as unavailable rather than pretending to generate.

## Optional GitHub Models chat inference

The app includes a server-side OpenAI-compatible chat adapter for GitHub Models.
It is opt-in and requires an account token with the needed Models permission and
a supported model id. GitHub's free quota/access can vary by account and plan;
verify the current terms before use. It is not anonymous, and no token should be
placed in frontend code or chat.

```sh
GITHUB_MODELS_ENABLE=true
GITHUB_MODELS_TOKEN=...          # secret setting; do not commit or paste into chat
GITHUB_MODELS_MODEL=publisher/model-id
```

When configured, choose **GitHub Models AI** in the app. Prompts are sent to
GitHub's inference endpoint. The local miniGPT remains available without a
provider; its quality is much lower. This text endpoint does not generate images
or video.

## Replicate setup (server-side only)

Set the following in the deployment's secret/environment settings (never in
frontend code or chat). The model identifiers must be valid Replicate `owner/name`
slugs for text-to-image and text-to-video models:

```sh
REPLICATE_ENABLE_MEDIA=true             # explicit opt-in to billed generation
REPLICATE_API_TOKEN=...                  # secret setting, do not commit
REPLICATE_IMAGE_MODEL=owner/image-model
REPLICATE_VIDEO_MODEL=owner/video-model
# Optional immutable version hashes:
REPLICATE_IMAGE_VERSION=64-character-version-hash
REPLICATE_VIDEO_VERSION=64-character-version-hash
# Optional model-specific input JSON; {{prompt}} is substituted server-side:
REPLICATE_VIDEO_INPUT_JSON='{"prompt":"{{prompt}}","duration":5}'
```

Without the explicit opt-in, token, and modality-specific model slug,
`/api/capabilities` reports the modality as unavailable. Input schemas differ by
model, so check the chosen model's official Replicate page before setting the
optional JSON template. The app sends prompts to Replicate only after the user
submits them, applies a small per-process limit of three jobs per client per ten
minutes, and polls prediction status; returned media URLs must use HTTPS.

## Research and agents

- [Deer-Flow](https://github.com/bytedance/deer-flow)
- [Alibaba DeepResearch](https://github.com/Alibaba-NLP/DeepResearch)
- [BettaFish](https://github.com/666ghj/BettaFish)
- [Scientific Agent Skills](https://github.com/K-Dense-AI/scientific-agent-skills)
- [Locally Uncensored](https://github.com/PurpleDoubleD/locally-uncensored)
- [ChatHub](https://github.com/chathub-dev/chathub)

The app offers two bounded discovery modes: read-only search over local source files with file/line citations, and unauthenticated public GitHub repository search via `api.github.com` (short cache and local rate guard). Neither downloads or executes repository code. GitHub code search requires authentication, and general deep web research is not implemented. Search queries are sent to GitHub when the user chooses that mode.

## Current local model inventory

The chat selector exposes only checkpoints that exist in the local `checkpoints/`
directory. The active v3 checkpoint is a 3.49M-parameter character-safe BPE
text-completion model; it is not an image, video, or robust instruction-following
model. Checkpoint files and token binaries are local generated artifacts and are
not committed to Git. The UI includes a working read-only Repo research mode.
Image and Video use a generic Replicate adapter but remain unavailable until a
server-side token and model slugs/input schemas are configured. Deep web research
is not connected.
