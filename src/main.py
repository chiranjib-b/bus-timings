import sys
from pathlib import Path
import time
from datetime import datetime, timezone, timedelta
from typing import get_args
import pygame
import sys

current_dir = Path(__file__).resolve().parent
if str(current_dir) not in sys.path:
    sys.path.insert(0, str(current_dir))

from constants import DIRECTIONS, BusStop, STOPS, API_CALL_INTERVAL_SECONDS
from processor import process_bus_stop, parse_bus_data
from print import print_dashboard_table
from display import LCDDisplay

# Only call the API (and show live times) between these Singapore-time hours: 08:00 <= now < 23:00
SG_TZ = timezone(timedelta(hours=8))
ACTIVE_START_HOUR = 8
ACTIVE_END_HOUR = 23

def is_active_hours(now=None) -> bool:
    now = now or datetime.now(SG_TZ)
    return ACTIVE_START_HOUR <= now.hour < ACTIVE_END_HOUR

def main():
    print(f"Running successfully on Python {sys.version.split()[0]}")
    display = LCDDisplay()
    target_directions = get_args(DIRECTIONS)
    last_api_call_time = 0
    paused = False
    try:
        while display.check_active():
            current_time = time.time()

            if not is_active_hours():
                if not paused:
                    print(f"Outside active hours ({ACTIVE_START_HOUR:02d}:00-{ACTIVE_END_HOUR:02d}:00 SGT). Pausing API calls.")
                    display.update_data({})  # drop stale times
                    display.set_message(f"Paused overnight - resumes at {ACTIVE_START_HOUR:02d}:00")
                    paused = True
                last_api_call_time = 0  # fetch immediately when the window reopens
                time.sleep(5)
                continue
            if paused:
                print("Active hours resumed. Fetching again.")
                display.set_message(None)
                paused = False

            if current_time - last_api_call_time >= API_CALL_INTERVAL_SECONDS:
                try:
                    status: dict[DIRECTIONS, dict[str, list[str]]] = {}
                    for direction in target_directions:
                        stop_data = STOPS.get(direction)
                        if not stop_data:
                            print(f"Warning: Direction key '{direction}' configuration details missing.")
                            continue
                            
                        stop = BusStop(stop_data["name"], stop_data["id"])
                        print(f"Processing stop ({direction}): {stop.name}...")
                        
                        bus_data = process_bus_stop(stop.id)
                        status[stop_data['columnHeader']] = parse_bus_data(bus_data)
                    
                    print_dashboard_table(status)
                    display.update_data(status)
                    
                except Exception as error:
                    display.update_text([
                        "⚠️ NETWORK ERROR OCCURRED",
                        f"Details: {str(error)}",
                        "Retrying next cycle..."
                    ])
                
                # Update time tracker benchmark
                last_api_call_time = current_time
            time.sleep(0.2)    
            
    except KeyboardInterrupt:
        print("\nStopping the continuous tracker gracefully. Goodbye!")

if __name__ == "__main__":
    main()
