#!/bin/sh
# Downloads the Whisper model and converts it for faster-whisper, which can't read the published
# format. Does nothing if the volume already holds this revision and quantization.
#
# The target is laid out like a Hugging Face cache, because that is where Speaches looks for
# models. It reads the model type from the README header.
set -eu

version="$SOURCE_REVISION-$QUANTIZATION"
repo="$HF_HUB_CACHE/models--$(echo "$MODEL_ID" | sed 's,/,--,')"

if [ "$(cat "$repo/refs/main" 2>/dev/null)" = "$version" ]; then
  echo "$MODEL_ID $version is up to date"
  exit 0
fi

python -m venv "$WORK_DIR/venv"
# shellcheck disable=SC1091
. "$WORK_DIR/venv/bin/activate"
pip install -q --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.16.0
pip install -q --no-cache-dir \
  accelerate==1.16.0 ctranslate2==4.9.5 safetensors==0.8.0 tokenizers==0.22.2 transformers==4.57.6

# HF_HUB_CACHE is the target, so the download gets a directory of its own
python - <<'PY'
import os
from huggingface_hub import snapshot_download
from transformers import WhisperTokenizerFast

source, work = os.environ["WORK_DIR"] + "/source", os.environ["WORK_DIR"]
snapshot_download(os.environ["SOURCE_REPO"], revision=os.environ["SOURCE_REVISION"],
                  local_dir=source, allow_patterns=["*.safetensors", "*.json", "*.txt"])
# faster-whisper needs tokenizer.json, which the source doesn't have
WhisperTokenizerFast.from_pretrained(source).save_pretrained(work + "/tokenizer")
PY

rm -rf "$repo/snapshots"
mkdir -p "$repo/refs" "$repo/blobs" "$repo/snapshots"
target="$repo/snapshots/$version"
ct2-transformers-converter --model "$WORK_DIR/source" --output_dir "$target" \
  --quantization "$QUANTIZATION" --low_cpu_mem_usage
cp "$WORK_DIR/tokenizer/tokenizer.json" "$WORK_DIR/source/preprocessor_config.json" "$target/"
cat > "$target/README.md" <<README
---
library_name: ctranslate2
pipeline_tag: automatic-speech-recognition
language: de
base_model: $SOURCE_REPO
---
README

# Last step: marks the model as complete
printf %s "$version" > "$repo/refs/main"
rm -rf "${WORK_DIR:?}"/*
ls -lh "$target"
