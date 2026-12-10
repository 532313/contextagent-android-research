#!/bin/sh
set -eu
cd "$(dirname "$0")"
task_device="${1:?Usage: ./deploy.sh DEVICE_SERIAL [import-qairt]}"
adb -s "$task_device" install -r -t build/outputs/apk/debug/ContextAgentRunner-debug.apk
if [ "${2:-}" = import-qairt ]; then
    adb -s "$task_device" shell 'run-as dev.contextagent.runner mkdir -p files/models/qairt'
    adb -s "$task_device" shell 'set -o pipefail; run-as com.geniex.demo tar -C files/geniex/models/qualcomm/Qwen2.5-VL-7B-Instruct -cf - . | run-as dev.contextagent.runner tar -C files/models/qairt -xf -'
    adb -s "$task_device" shell 'run-as dev.contextagent.runner ls -lh files/models/qairt'
fi
adb -s "$task_device" shell am start -n dev.contextagent.runner/.MainActivity
