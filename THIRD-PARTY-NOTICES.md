# Third-party notices

Heym's own source code is licensed under the [MIT License](LICENSE) with the [Commons Clause](COMMONS-CLAUSE.md). That license does not cover the third-party components Heym ships with. Each of them stays the property of its authors and keeps its own license.

This file names the AI models and tools inside the Heym images and the ones `run.sh` downloads. The complete package list of a release, with versions and licenses, is in the SBOM attached to that release on [GitHub](https://github.com/heymrun/heym/releases).

## Models

### Supertonic 3 (text to speech)

- Used by: the Converter node's **Text to Audio** and the **Heym (built-in)** voice in Settings
- Copyright (c) 2026 Supertone Inc.
- Source: <https://huggingface.co/Supertone/supertonic-3>, unmodified
- License: BigScience Open RAIL-M. The full text is installed next to the model, in `/opt/heym/tts/LICENSE` in the images and in `backend/.cache/tts/LICENSE` with `run.sh`

**Use restrictions.** The model may be used commercially, but not for every purpose. By using it you agree to the restrictions in Attachment A of its license, and you must pass them on to anyone you give the model or access to it:

> You agree not to use the Model or Derivatives of the Model:
>
> - (a) In any way that violates any applicable national, federal, state, local or international law or regulation;
> - (b) For the purpose of exploiting, harming or attempting to exploit or harm minors in any way;
> - (c) To generate or disseminate verifiably false information and/or content with the purpose of harming others;
> - (d) To generate or disseminate personal identifiable information that can be used to harm an individual;
> - (e) To generate or disseminate information and/or content (e.g. images, code, posts, articles), and place the information and/or content in any context (e.g. bot generating tweets) without expressly and intelligibly disclaiming that the information and/or content is machine generated;
> - (f) To defame, disparage or otherwise harass others;
> - (g) To impersonate or attempt to impersonate (e.g. deepfakes) others without their consent;
> - (h) For fully automated decision making that adversely impacts an individual’s legal rights or otherwise creates or modifies a binding, enforceable obligation;
> - (i) For any use intended to or which has the effect of discriminating against or harming individuals or groups based on online or offline social behavior or known or predicted personal or personality characteristics;
> - (j) To exploit any of the vulnerabilities of a specific group of persons based on their age, social, physical or mental characteristics, in order to materially distort the behavior of a person pertaining to that group in a manner that causes or is likely to cause that person or another person physical or psychological harm;
> - (k) For any use intended to or which has the effect of discriminating against individuals or groups based on legally protected characteristics or categories;
> - (l) To provide medical advice and medical results interpretation;
> - (m) To generate or disseminate information for the purpose to be used for administration of justice, law enforcement, immigration or asylum processes, such as predicting an individual will commit fraud/crime commitment (e.g. by text profiling, drawing causal relationships between assertions made in documents, indiscriminate and arbitrarily-targeted use).

If a purpose on this list is part of your use case, choose another voice provider for it. Heym does not load the model until somebody uses one of the two features above.

### Whisper small (speech to text)

- Used by: the Converter node's **Audio to Text**, media in vector stores, and voice mode with the built-in voice
- Copyright (c) 2022 OpenAI; ggml conversion Copyright (c) 2023-2026 The ggml authors
- Source: <https://huggingface.co/ggerganov/whisper.cpp>
- License: MIT

### Tesseract language data (OCR)

- Source: <https://github.com/tesseract-ocr/tessdata_fast>, from Debian packages
- License: Apache-2.0

## Tools and libraries

| Component | Used for | License |
|-----------|----------|---------|
| [supertonic](https://github.com/supertone-inc/supertonic-py) | Runs the Supertonic model | MIT |
| [ONNX Runtime](https://github.com/microsoft/onnxruntime) | Runs the Supertonic model | MIT |
| [num2words](https://github.com/savoirfairelinux/num2words) | Numbers as words in spoken text | LGPL |
| [langdetect](https://github.com/Mimino666/langdetect) | Language of a text | Apache-2.0 |
| [whisper.cpp](https://github.com/ggml-org/whisper.cpp) and pywhispercpp | Run the Whisper model | MIT |
| [libsndfile](https://github.com/libsndfile/libsndfile) and soundfile | Read and write audio | LGPL-2.1-or-later, BSD-3-Clause |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) | OCR | Apache-2.0 |
| [Poppler](https://poppler.freedesktop.org/) command line tools | PDF pages as images | GPL-2.0 or GPL-3.0 |
| [pandoc](https://pandoc.org) | Document conversion | GPL-2.0-or-later |
| [WeasyPrint](https://weasyprint.org) | PDF output | BSD-3-Clause |
| [psycopg2](https://www.psycopg.org) | PostgreSQL driver | LGPL-3.0-or-later with exceptions |
| [Git](https://git-scm.com) | Coding agent workspaces | GPL-2.0 |
| [bubblewrap](https://github.com/containers/bubblewrap) | Sandboxing | LGPL-2.0-or-later |
| [OpenAI Codex CLI](https://github.com/openai/codex) | Codex node | Apache-2.0 |
| [OpenCode](https://github.com/anomalyco/opencode) | OpenCode Go node | MIT |

Heym starts the GPL tools as separate programs and does not modify them. The license texts of all Debian packages are in the images under `/usr/share/doc/<package>/copyright`, and their sources are available from [Debian](https://sources.debian.org).
