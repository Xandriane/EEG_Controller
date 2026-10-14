import time, csv
from neurosdk.scanner import Scanner
from neurosdk.cmn_types import SensorFamily, SensorCommand

rows = []
first = []

def on_signal(sensor, data):
    for s in data:
        rows.append([s.PackNum, s.Marker] + list(s.Samples))

scanner = Scanner([SensorFamily.LEBrainBit2])
scanner.start()
time.sleep(5)
scanner.stop()

found = []
for attempt in range(3):
    scanner.start()
    time.sleep(10)
    scanner.stop()
    found = scanner.sensors()
    if found:
        break
    print("Scan", attempt + 1, "found nothing, retrying...")

if not found:
    raise SystemExit("Headband not found after 3 scans")

sensor = scanner.create_sensor(found[0])
print("Connected:", sensor.name, sensor.state)
print("Sampling frequency:", sensor.sampling_frequency)
print("Supported commands:", sensor.commands)
print("Supported features:", sensor.features)

sensor.signalDataReceived = on_signal
sensor.exec_command(SensorCommand.StartSignal)
time.sleep(30)                       # record 30 seconds
sensor.exec_command(SensorCommand.StopSignal)
sensor.disconnect()

if rows:
    with open("eeg_recording.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pack", "marker", "ch1", "ch2", "ch3", "ch4"])
        w.writerows(rows)
print("Saved", len(rows), "samples")
