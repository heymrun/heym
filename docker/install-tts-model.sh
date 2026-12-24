#!/bin/sh
# Downloads the Supertonic 3 model behind the Converter node's textToAudio conversion.
# The model has its own license, which is installed next to it: see THIRD-PARTY-NOTICES.md.
# Usage: install-tts-model.sh TARGET_DIR
set -eu

# The revision the `supertonic` package in backend/pyproject.toml is tested with.
MODEL_REVISION="724fb5abbf5502583fb520898d45929e62f02c0b"
MODEL_URL="https://huggingface.co/Supertone/supertonic-3/resolve/${MODEL_REVISION}"

# LICENSE stays last: the backend takes a directory that has it as complete.
MODEL_FILES="
c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db onnx/duration_predictor.onnx
c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff onnx/text_encoder.onnx
42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09 onnx/tts.json
9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f onnx/unicode_indexer.json
883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c onnx/vector_estimator.onnx
085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba onnx/vocoder.onnx
bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2 voice_styles/F1.json
7c722c6a72707b1a77f035d67f0d1351ba187738e06f7683e8c72b1df3477fc6 voice_styles/F2.json
12f6ef2573baa2defa1128069cb59f203e3ab67c92af77b42df8a0e3a2f7c6ab voice_styles/F3.json
c2fa764c1225a76dfc3e2c73e8aa4f70d9ee48793860eb34c295fff01c2e032b voice_styles/F4.json
45966e73316415626cf41a7d1c6f3b4c70dbc1ba2bee5c1978ef0ce33244fc8d voice_styles/F5.json
e35604687f5d23694b8e91593a93eec0e4eca6c0b02bb8ed69139ab2ea6b0a5b voice_styles/M1.json
b76cbf62bac707c710cf0ae5aba5e31eea1a6339a9734bfae33ab98499534a50 voice_styles/M2.json
ea1ac35ccb91b0d7ecad533a2fbd0eec10c91513d8951e3b25fbba99954e159b voice_styles/M3.json
ca8eefad4fcd989c9379032ff3e50738adc547eeb5e221b82593a6d7b3bac303 voice_styles/M4.json
dd22b92740314321f8ae11c5e87f8dd60d060f15dd3a632b5adf77f471f77af2 voice_styles/M5.json
0d944a9110fed9a9602d60e0423a272903e7bd21ab060490774efc77c2275e9f LICENSE
"

TARGET_DIR="${1:?usage: install-tts-model.sh TARGET_DIR}"

checksum() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | cut -d' ' -f1
    else
        shasum -a 256 "$1" | cut -d' ' -f1
    fi
}

mkdir -p "$TARGET_DIR/onnx" "$TARGET_DIR/voice_styles"
echo "$MODEL_FILES" | while read -r sha256 file; do
    [ -n "$sha256" ] || continue
    target="${TARGET_DIR}/${file}"
    if [ -f "$target" ] && [ "$(checksum "$target")" = "$sha256" ]; then
        continue
    fi
    # Not complete until the license is written again.
    rm -f "$TARGET_DIR/LICENSE"
    curl -fsSL --retry 5 --retry-all-errors --retry-delay 2 -o "${target}.part" "${MODEL_URL}/${file}"
    if [ "$(checksum "${target}.part")" != "$sha256" ]; then
        rm -f "${target}.part"
        echo "install-tts-model: checksum mismatch for ${file}" >&2
        exit 1
    fi
    mv "${target}.part" "$target"
done
