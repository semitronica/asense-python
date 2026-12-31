"""Table, field and unit descriptions served by the MCP ``describe_table`` tool.

Everything here is copied from the Asense data-model docs
(asense-landing ``content/docs/data-model/*.mdx``, verified 2026-10-30 against
asense_api_local @ edb81d2). Do not add a field or a unit that the docs do not
list. A field is ``(name, type, unit, description)``; ``unit`` is ``""`` when the
docs give none.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

Field = Tuple[str, str, str, str]

#: Notes that hold for every table.
GENERAL_NOTES: List[str] = [
    "Times are UTC and are set on the device when the data is measured, not when it reaches the cloud.",
    "A field the device does not measure or send is returned as 0 (for example w_s is 0 when no anemometer is connected).",
    "The API converts raw sensor values to physical units before it answers.",
    "This server never sets merge=false, so the fields documented as 'Only with merge=false' do not appear.",
]

TABLE_DOCS: Dict[str, dict] = {
    "acc": {
        "summary": "Raw three-axis acceleration, plus temperature and wind at each packet.",
        "description": (
            "The raw accelerometer signal, recorded in packets: each packet is a short block of evenly "
            "spaced samples on all three axes, and the API gives every sample its own time. Merged by "
            "default: every packet in a page is joined into one series. High-rate table: keep windows short."
        ),
        "fields": [
            ("acc_x", "series", "g", "Acceleration on the X axis, one point per sample."),
            ("acc_y", "series", "g", "Acceleration on the Y axis, one point per sample."),
            ("acc_z", "series", "g", "Acceleration on the Z axis, one point per sample."),
            ("tamb", "series", "°C", "Temperature, one point per packet, at the packet time."),
            ("w_s", "series", "m/s", "Wind speed from a connected anemometer, one point per packet. Zero when none is connected."),
            ("w_d", "series", "degrees", "Wind direction, in steps of 22.5°, one point per packet. Zero when none is connected."),
            ("odr", "number", "Hz", "Output data rate: samples per second per axis. Only with merge=false."),
            ("scale", "number", "g", "Full-scale range the sensor was set to. Only with merge=false."),
            ("seq", "integer", "", "Packet counter from the device. Only with merge=false."),
        ],
        "notes": [
            "In query_table results each row is one sample; tamb, w_s and w_d are set only on the last sample of a packet.",
        ],
    },
    "gyr": {
        "summary": "Raw three-axis angular rate from the gyroscope.",
        "description": (
            "The raw gyroscope signal. Like acc, it is stored in packets of evenly spaced samples, and the "
            "API gives every sample its own time. High-rate table: keep windows short."
        ),
        "fields": [
            ("gyr_x", "series", "°/s", "Angular rate on the X axis, one point per sample."),
            ("gyr_y", "series", "°/s", "Angular rate on the Y axis, one point per sample."),
            ("gyr_z", "series", "°/s", "Angular rate on the Z axis, one point per sample."),
            ("odr", "number", "Hz", "Output data rate. Only with merge=false."),
            ("scale", "number", "°/s", "Full-scale range the gyroscope was set to. Only with merge=false."),
            ("seq", "integer", "", "Packet counter from the device. Only with merge=false."),
        ],
        "notes": [
            "The gyroscope and the accelerometer are separate parts with separate clocks; with sync_acc_gyr on, "
            "the API moves each gyroscope packet onto the time of the accelerometer packet recorded up to 200 ms "
            "before it. This server does not set sync_acc_gyr, so the API's own default applies.",
        ],
    },
    "ain": {
        "summary": "Two analog input channels, in millivolts, for external sensors wired to an Asense amplifier.",
        "description": (
            "The two analog input channels of an Asense amplifier. External sensors, such as geophones or "
            "strain gauges, are wired to these inputs. Stored in packets of evenly spaced samples. "
            "High-rate table: keep windows short."
        ),
        "fields": [
            ("ain_a", "series", "mV", "Voltage on channel A, one point per sample."),
            ("ain_b", "series", "mV", "Voltage on channel B, one point per sample."),
            ("odr", "number", "Hz", "Output data rate. Only with merge=false."),
            ("scale", "number", "mV per count", "Conversion factor the device reported. Only with merge=false."),
            ("seq", "integer", "", "Packet counter from the device. Only with merge=false."),
        ],
        "notes": [
            "To turn millivolts into the quantity your sensor measures, apply that sensor's own calibration factor.",
        ],
    },
    "fft": {
        "summary": "Acceleration spectra worked out on the sensor, one axis per stored record.",
        "description": (
            "Frequency spectra of the acceleration signal. The sensor computes them itself, over a 20-second "
            "stretch of data, and sends one spectrum per axis. Each spectrum gives the vibration amplitude at "
            "each frequency. With merge=true (the default) the X, Y and Z records of each UTC hour are joined "
            "into one item; its time is that of the hour's first record."
        ),
        "fields": [
            ("fft_x", "series", "g", "Spectrum of the X axis for one UTC hour, keyed by frequency in Hz. Only with merge=true."),
            ("fft_y", "series", "g", "Spectrum of the Y axis for one UTC hour, keyed by frequency in Hz. Only with merge=true."),
            ("fft_z", "series", "g", "Spectrum of the Z axis for one UTC hour, keyed by frequency in Hz. Only with merge=true."),
            ("fft", "series", "g", "One spectrum, keyed by frequency in Hz. Only with merge=false."),
            ("axis", "string", "", "Axis of the spectrum: \"0\" for X, \"1\" for Y, \"2\" for Z. Only with merge=false."),
            ("odr", "number", "Hz", "Output data rate of the signal the spectrum was computed from. Only with merge=false."),
            ("scale", "number", "g", "Full-scale range of the accelerometer. Only with merge=false."),
        ],
        "notes": [
            "The API currently builds the frequency keys for the standard 50 Hz output data rate. If a device "
            "runs at another rate, do not rely on the frequency axis of this table.",
            "In query_table results each row is one (time, freq) pair, with freq in Hz.",
            "The data table also lists the two strongest peaks of each spectrum, with their frequency and amplitude.",
        ],
    },
    "data": {
        "summary": "One summary record per measurement window (usually hourly): acceleration statistics, tilt angles, main frequencies, inputs, location and weather.",
        "description": (
            "The quickest way to follow a structure over weeks or months. A sensor sends one summary record "
            "for each measurement window, usually once an hour. Each record holds statistics the sensor worked "
            "out from the raw signal, so tilt and vibration can be tracked without reading raw acc data. "
            "Supports newest_first."
        ),
        "fields": [
            ("time", "integer", "ms", "Time of the record, Unix milliseconds, UTC (shown as ISO 8601 in results)."),
            ("aavgx", "number", "g", "Average acceleration on the X axis over the window."),
            ("aavgy", "number", "g", "Average acceleration on the Y axis over the window."),
            ("aavgz", "number", "g", "Average acceleration on the Z axis over the window."),
            ("amaxx", "number", "g", "Highest acceleration on the X axis."),
            ("amaxy", "number", "g", "Highest acceleration on the Y axis."),
            ("amaxz", "number", "g", "Highest acceleration on the Z axis."),
            ("aminx", "number", "g", "Lowest acceleration on the X axis."),
            ("aminy", "number", "g", "Lowest acceleration on the Y axis."),
            ("aminz", "number", "g", "Lowest acceleration on the Z axis."),
            ("theta", "number", "degrees", "Tilt angle of the sensor."),
            ("phi", "number", "degrees", "Tilt angle of the sensor."),
            ("nx1", "number", "Hz", "Frequency of the strongest peak in the spectrum of the X axis."),
            ("ny1", "number", "Hz", "Frequency of the strongest peak in the spectrum of the Y axis."),
            ("nz1", "number", "Hz", "Frequency of the strongest peak in the spectrum of the Z axis."),
            ("nx2", "number", "Hz", "Frequency of the second strongest peak, X axis."),
            ("ny2", "number", "Hz", "Frequency of the second strongest peak, Y axis."),
            ("nz2", "number", "Hz", "Frequency of the second strongest peak, Z axis."),
            ("mx1", "number", "g", "Amplitude of the strongest peak, X axis."),
            ("my1", "number", "g", "Amplitude of the strongest peak, Y axis."),
            ("mz1", "number", "g", "Amplitude of the strongest peak, Z axis."),
            ("mx2", "number", "g", "Amplitude of the second strongest peak, X axis."),
            ("my2", "number", "g", "Amplitude of the second strongest peak, Y axis."),
            ("mz2", "number", "g", "Amplitude of the second strongest peak, Z axis."),
            ("in_a", "number", "mV", "Voltage on analog input A."),
            ("in_b", "number", "mV", "Voltage on analog input B."),
            ("lat", "number", "degrees", "Latitude from the device's GPS, decimal."),
            ("long", "number", "degrees", "Longitude from the device's GPS, decimal."),
            ("tamb", "number", "°C", "Temperature."),
            ("w_s", "number", "m/s", "Wind speed from a connected anemometer."),
            ("w_d", "number", "degrees", "Wind direction, in steps of 22.5°."),
            ("w_s_avg_0", "number", "m/s", "Wind speed average, oldest of six 10-minute steps ending at the whole hour of the record."),
            ("w_s_avg_1", "number", "m/s", "Wind speed average, second of six 10-minute steps."),
            ("w_s_avg_2", "number", "m/s", "Wind speed average, third of six 10-minute steps."),
            ("w_s_avg_3", "number", "m/s", "Wind speed average, fourth of six 10-minute steps."),
            ("w_s_avg_4", "number", "m/s", "Wind speed average, fifth of six 10-minute steps."),
            ("w_s_avg_5", "number", "m/s", "Wind speed average, newest of six 10-minute steps; the whole hour the record falls in."),
            ("odr", "number", "Hz", "Output data rate of the raw signal. Only with merge=false."),
            ("scale", "number", "g", "Accelerometer full-scale range. Only with merge=false."),
        ],
        "notes": [
            "w_s_avg is a series of six wind-speed averages, 10 minutes apart; in results it is flattened to w_s_avg_0 (oldest) to w_s_avg_5 (newest).",
        ],
    },
    "env": {
        "summary": "Readings from environmental sensors (dust, noise) together with the device's power status; usually one record every 10 minutes.",
        "description": (
            "Readings of Asense environmental sensors, such as the noise and dust sensor. Each record also "
            "reports the device's power status: battery, solar panel and external supply. Supports newest_first."
        ),
        "fields": [
            ("pm1_ug/m3", "number", "µg/m³", "PM1 mass concentration, estimated."),
            ("pm2_5_ug/m3", "number", "µg/m³", "PM2.5 mass concentration, measured."),
            ("pm10_ug/m3", "number", "µg/m³", "PM10 mass concentration, estimated."),
            ("pm1_/cm3", "number", "particles/cm³", "PM1 particle count, estimated."),
            ("pm2_5_/cm3", "number", "particles/cm³", "PM2.5 particle count, estimated."),
            ("pm10_/cm3", "number", "particles/cm³", "PM10 particle count, estimated."),
            ("is_ob_ov", "integer", "", "1 when the dust sensor reports an obstruction. While it is 1, the PM values are not valid readings."),
            ("spl_avg_db", "number", "dB", "Average sound pressure level (Leq over the 10-minute record), unweighted."),
            ("spl_pk_db", "number", "dB", "Peak sound pressure level (highest 100 ms level in the record), unweighted."),
            ("spl_avg_dba", "number", "dB(A)", "Average A-weighted level."),
            ("spl_pk_dba", "number", "dB(A)", "Peak A-weighted level."),
            ("spl_avg_uv", "number", "", "Older field. Devices that do not yet send the _dba fields put dB(A) x 100 here, so 6750 means 67.50 dB(A)."),
            ("spl_pk_uv", "number", "", "Older field. Devices that do not yet send the _dba fields put dB(A) x 100 here, so 6750 means 67.50 dB(A)."),
            ("bat_mv", "integer", "mV", "Battery voltage."),
            ("pv_mv", "integer", "mV", "Solar panel voltage."),
            ("in_mv", "integer", "mV", "External supply voltage."),
            ("soc", "number", "", "Battery state of charge, as reported by the device."),
            ("prod_mvas", "integer", "mV·A·s", "Energy counter for power produced, as reported by the device."),
            ("cons_mvas", "integer", "mV·A·s", "Energy counter for power consumed, as reported by the device."),
            ("run_sec", "number", "s", "Time the device has been running."),
            ("temp_c", "number", "°C", "Temperature."),
            ("lat", "number", "degrees", "Latitude, decimal."),
            ("long", "number", "degrees", "Longitude, decimal."),
        ],
        "notes": [
            "The dust sensor measures PM2.5 directly (±10 µg/m³ or ±10%). PM1, PM10 and the particle counts are "
            "estimated from it, assuming the size distribution of Arizona Road Dust.",
            "While is_ob_ov is 1 the PM values are not valid readings.",
            "spl_avg_uv and spl_pk_uv hold dB(A) x 100 on older devices: 6750 means 67.50 dB(A).",
            "Some field names contain a '/', for example pm2_5_ug/m3.",
        ],
    },
    "connected": {
        "summary": "A record each time a device connects to or disconnects from the cloud.",
        "description": (
            "A log of the device's connection to the cloud. Use it to see when a sensor was online, or to find "
            "the last time it was heard from. Supports newest_first."
        ),
        "fields": [
            ("id", "string", "", "Device ID."),
            ("time", "integer", "ms", "Time of the event, Unix milliseconds, UTC (shown as ISO 8601 in results)."),
            ("isConnected", "boolean", "", "true when the device connected and false when it disconnected. Absent on records that don't say."),
        ],
        "notes": [
            "Records may carry other columns from the connection event. They are passed through as they are.",
        ],
    },
}


def field_units(table: str) -> Dict[str, str]:
    """Map each field of ``table`` that has a unit in the docs to that unit."""
    return {name: unit for name, _type, unit, _desc in TABLE_DOCS[table]["fields"] if unit}


def describe(table: str) -> dict:
    """Return the ``describe_table`` payload for ``table``."""
    doc = TABLE_DOCS[table]
    return {
        "table": table,
        "summary": doc["summary"],
        "description": doc["description"],
        "fields": [
            {"name": n, "type": t, "unit": u or None, "description": d} for n, t, u, d in doc["fields"]
        ],
        "notes": list(doc["notes"]) + GENERAL_NOTES,
    }
