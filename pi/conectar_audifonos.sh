#!/bin/bash
# Conecta los audifonos Bluetooth (reintenta, porque a veces falla el primer
# intento). Uso: conectar_audifonos.sh [MAC]
MAC="${1:-${BT_MAC:-27:0F:41:22:47:AF}}"

for i in 1 2 3 4 5 6 7 8; do
    if bluetoothctl info "$MAC" 2>/dev/null | grep -q "Connected: yes"; then
        exit 0
    fi
    bluetoothctl connect "$MAC" >/dev/null 2>&1 && exit 0
    sleep 4
done

# No se conecto: los lentes siguen funcionando (hablan por el altavoz local
# solo si hay uno), pero se avisa en el registro
echo "[AVISO] No se pudo conectar a $MAC"
exit 0
