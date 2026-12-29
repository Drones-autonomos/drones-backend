#!/bin/bash
# Activa el entorno virtual
source venv/bin/activate

# Coordenadas UAQ Campus Juriquilla, Querétaro — Base 2 (base de carga,
# estacionamiento noroeste): el dron despega y aterriza siempre aquí.
# Formato: lat,lon,altitud_msnm,heading
HOME_LOCATION="20.705145,-100.444093,1800,353"

echo "Iniciando simulador en Base 2 (base de carga), UAQ Juriquilla..."

# Forzamos el locale a C para que el simulador (C++) entienda el punto decimal
export LC_ALL=C

# Ejecutamos el binario ArduPilot SITL directamente (sin el wrapper Python de dronekit-sitl)
# --wipe  : borra EEPROM para evitar coordenadas cacheadas de sesiones anteriores
# --model : tipo de aeronave simulada
~/.dronekit/sitl/copter-3.3/apm \
    --home=$HOME_LOCATION \
    --model=quad \
    --wipe \
    -I0
