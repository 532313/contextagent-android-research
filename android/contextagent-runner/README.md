# ContextAgent Runner

Runner 0.25 hosts the shared Python agent in Chaquopy and calls on-device models through GenieX. Gradle stages the Python modules, prompts, and evaluation fixtures from this checkout before packaging the app.

## Build

From the repository root, first follow the upstream preparation step in the [main README](../../README.md). Install a JDK compatible with the Gradle wrapper, Android SDK platform 37, and Python 3.12. Use `JAVA_HOME` and `ANDROID_HOME` if those tools are outside the usual system paths. Set `CONTEXTAGENT_PYTHON` to the Python executable if Chaquopy cannot locate it by itself.

```sh
cd android/contextagent-runner
./build.sh testDebugUnitTest assembleDebug
```

To update a previously installed debug build, set `CONTEXTAGENT_DEBUG_KEYSTORE` to the original debug signing key before building. The signing key is kept outside this checkout. A fresh build uses Android's default debug signing when this variable is unset.

## Run on a phone

Use `adb devices` to find the device serial. The default model is Qwen2.5-VL-7B QAIRT. The second argument to `deploy.sh` can be `import-qairt` to import the model from a compatible GenieX demo install that already contains it. For the separate SFT text model, use the verified export directory and on-device benchmark copy expected by `tools/install_sft_model.py`.

From the repository root:

```sh
./android/contextagent-runner/deploy.sh SERIAL
python3.12 tools/run_phone.py python_test --serial SERIAL
python3.12 tools/run_phone.py benchmark --serial SERIAL --tools sandbox --limit 1
```

For optional offline Mandarin recognition, download the public [Vosk small Chinese model 0.22](https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip) and extract it next to a copy of `tools/speech-model.json`. The importer verifies each model file before staging it on the phone. From the repository root run:

```sh
python tools/install_offline_speech_assets.py --serial SERIAL --model-audit /path/to/speech-model.json
```

Collected runs are written to `artifacts/phone-run/`. For archived runs elsewhere, use `tools/evaluate_mobile.py --run-root DIRECTORY --index INDEX_JSON`.
