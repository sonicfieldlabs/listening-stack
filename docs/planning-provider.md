# Optional local planning provider

The Station reuses Oída's existing provider interface. The optional gateway is hosted by the existing Oída environment; inference runs in a separate MLX environment. No saved provider selection is rewritten.

Use an explicit private bundle directory with pinned checkpoint revisions, runtime lock, component notices, evaluation receipt and file hashes. The default installer does not provision this optional runtime. A checkpoint is admitted only by an independent evaluation bound to its exact artifacts.

Recreate the deployment manifest only after reviewing the pinned files and local evaluation:

```sh
python -m listening_stack.planning \
  --root "$HOME/.local/share/listening-stack-local/reasoner" \
  --oida /absolute/path/to/oida \
  --evaluation /path/to/private/evaluation/evaluation.json
```

Use Python 3.12 or newer with the installer package available. This command provisions from existing local artifacts; it does not install dependencies or download models. A different inference worker requires a new evaluation receipt. Changed checkpoint or runtime files invalidate admission. The credential is private and should never be copied into browser configuration.

Set `OIDA_LOCAL_REASONING_CONFIG` to the resulting `deployments.json` for Oída and the gateway. Run `python -m uvicorn oida.reasoning.local.gateway:create_app --factory --host 127.0.0.1 --port 5194` in the Oída environment, with its source and shared akousma package available. The gateway uses the manifest's separate Python for inference, the existing shared heavy-job resource directory, and no inference-time downloads. Start the gateway explicitly through your local supervisor.

To disable the provider, stop the supervisor, remove its planning service entry and `OIDA_LOCAL_REASONING_CONFIG`, then restart. Keep the listening/model/data directories. If a saved preset explicitly selected `local_ecology`, choose another existing provider; unavailable selections fail explicitly rather than silently substituting a model. All other provider configurations and listening records remain intact.

## Inquiry framing and re-admission (21 October 2026)

Oída `648c9ce` changed the worker and gateway after the 25 September admission, and the
worker then imported Oída inside the model environment, so every call failed and the
gateway refused the changed files. The repaired worker classifies planning, routing and
inquiry without Oída. Real retained accounts give the 4B model about 5,000 prompt tokens. The
worker now caps inquiry answers at 6 blocks, 3 hypotheses and 4 uncertainties, requires
one to six offered references per item and accepts one leading Markdown fence. The caps
are stated in the prompt and enforced when the answer is validated. The same 24 admission
cases pass again. Six representative
real-account inquiries from separate development clips pass 4/6; the two failures label a
model-written summary as a fact. Recreate the manifest with the evaluation receipt that
contains only the admission cases, and record the representative result beside it.

## Isolated candidate endpoints

The optional deployment JSON can set `base_url`, for example
`http://127.0.0.1:55194/v1`, to match an independently launched candidate gateway.
Omitting it preserves the historical `http://127.0.0.1:5194/v1` default.
Only valid loopback HTTP(S) endpoints are admitted; URL credentials, queries,
fragments and external hosts are refused without replacing built-in providers.
This field does not launch a gateway, change its listen port, copy credentials
or qualify a model. Use a separate manifest and private token for the candidate;
leave the existing service configuration unchanged. Rebind worker paths only
after confirming exact bytes against the retained evaluation, then verify the
complete selected artifact/runtime inventory before inference.

## Check a candidate configuration

Run `listening-stack doctor --stack-config /absolute/path/to/stack.toml --json`
on a trusted local configuration. This scoped check reads only the planner settings
and artifacts. It verifies the loopback port, private credential permissions, runtime
and model files, component review, evaluated worker, gateway and admitted task families.
It can read several gigabytes. The check starts no process and makes no network request.
A disabled planner reports informational status. A missing or inconsistent selection fails.
Run the normal Doctor separately for the rest of an installed stack.

Keep the gateway credential private. After moving a checkpoint or changing a runtime,
recheck the exact artifacts and run a bounded operation through the candidate gateway.
Preserve any failed families as unavailable. Existing saved selections must not be rewritten.
