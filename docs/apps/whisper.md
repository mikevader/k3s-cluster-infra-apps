# Whisper (speech recognition)

Turns Swiss German speech into High German text for the AI agents, so far only for
[Rahel](rahel.md). It runs [Speaches](https://github.com/speaches-ai/speaches), an
OpenAI-compatible server around faster-whisper, on the GPU of `k3sworker07`. Audio stays in the
cluster. Namespace `whisper`, manifests in `apps/80-agents/whisper/`.

| | |
|---|---|
| URL in the cluster | `http://whisper.whisper.svc:8000/v1` |
| Model name in requests | `framsburg/whisper-large-stt4sg` |
| Login | none; the network policy admits only the agents listed in `agents.yaml` |

## Model

[`matildecs/whisper-large-stt4sg`](https://huggingface.co/matildecs/whisper-large-stt4sg), a
Whisper large-v2 trained on Swiss German (Apache 2.0). In a
comparison on 5750 clips of the ASGDTS test set it gets about 20 % of the words wrong, the best
result among the models that fit on the 8 GB card. Part of that is wording rather than mistakes
(*das* instead of *dies*), but names and numbers do get misheard.

faster-whisper can't read the published format. The init container `prepare-model` therefore
downloads the model (6 GB) and converts it onto the PVC `whisper-models` (1.6 GB). It does this
on the first start and whenever `SOURCE_REVISION` or `QUANTIZATION` changes; otherwise it exits
immediately.

## GPU

Plex and Whisper share the GPU through time slicing (`apps/10-core/nvidia/values.yaml`): the node
reports two GPUs, and each pod requests one. The shares don't limit GPU memory. Whisper keeps its
model loaded; to free the memory between messages, set `STT_MODEL_TTL` to a number of seconds.
The next message then waits until the model is loaded again.

A third GPU workload needs a higher `replicas` value there.

## Operation

```sh
# first start: download and conversion
kubectl -n whisper logs deploy/whisper -c prepare-model -f
# how long each recording took
kubectl -n whisper logs deploy/whisper | grep Transcribed
# GPU memory and load
kubectl -n whisper exec deploy/whisper -- nvidia-smi
```

- **`Unexpected streaming transcription response type` in the log:** appears with every request and
  is harmless.
- **Every recording gives the same or an unrelated sentence, with status 200:** check that
  `WHISPER__COMPUTE_TYPE` is `int8_float32`. With `float16` the T1000 computes only invalid numbers.
- **Pod stays `Pending` with `Insufficient nvidia.com/gpu`:** time slicing isn't active.
  `kubectl get node k3sworker07 -o jsonpath='{.status.allocatable.nvidia\.com/gpu}'` must print `2`.
- **Another agent should use it:** add its namespace to `whisper.networkPolicy.extraIngress` and
  give it a matching `extraEgress`, both in `apps-root-config/applications/agents.yaml`.
