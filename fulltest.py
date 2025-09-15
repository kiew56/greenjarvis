import RPi.GPIO as GPIO
import time
import board
import adafruit_dht
import speech_recognition as sr
from gtts import gTTS
import os
import pygame
import threading
import random
from datetime import datetime, timedelta
import tkinter as tk
from tkinter import ttk
import sv_ttk  # Sun Valley theme for modern look

# Pin configurations
DHT_PIN = board.D27  # DHT11 for temperature and humidity
LDR_PIN = 21  # LDR for light level
TRIGGER_PIN = 4  # Ultrasonic trigger
ECHO_PIN = 17  # Ultrasonic echo
FAN_IN1 = 23  # Fan control (simple on/off)
FAN_IN2 = 24  # Not used, setup for completeness
LIGHT_PWM_PIN = 18  # PWM pin for light dimming
VOLTAGE_PIN = 26  # Placeholder for voltage sensor (assumes digital; use ADC for analog)

# Constants
LIGHT_THRESHOLD = 60  # Light % threshold for dimming
TEMP_HIGH_THRESHOLD = 25.0  # Celsius threshold for fan auto-on
NO_MOTION_TIMEOUT = timedelta(minutes=5)  # Time to turn off if no presence
DISTANCE_THRESHOLD = 200  # cm; presence detected if < this
VOLTAGE_SCALE = 5.0 / 1023  # Placeholder scaling for voltage (adjust for ADC)

# Setup GPIO
GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)

# DHT setup
dht_device = adafruit_dht.DHT11(DHT_PIN)

# LDR setup (RC time method)
def read_ldr():
    count = 0
    GPIO.setup(LDR_PIN, GPIO.OUT)
    GPIO.output(LDR_PIN, False)
    time.sleep(0.1)
    GPIO.setup(LDR_PIN, GPIO.IN)
    while GPIO.input(LDR_PIN) == GPIO.LOW:
        count += 1
    max_count = 2000  # Adjust based on calibration
    percent = max(0, min(100, int(100 - (count / max_count * 100))))
    return percent

# Ultrasonic distance
def get_distance():
    GPIO.setup(TRIGGER_PIN, GPIO.OUT)
    GPIO.setup(ECHO_PIN, GPIO.IN)
    GPIO.output(TRIGGER_PIN, False)
    time.sleep(0.0002)
    GPIO.output(TRIGGER_PIN, True)
    time.sleep(0.00001)
    GPIO.output(TRIGGER_PIN, False)
    start_time = time.time()
    stop_time = time.time()
    while GPIO.input(ECHO_PIN) == 0:
        start_time = time.time()
    while GPIO.input(ECHO_PIN) == 1:
        stop_time = time.time()
    pulse_duration = stop_time - start_time
    return round(pulse_duration * 17150, 2)

# Fan control
GPIO.setup(FAN_IN1, GPIO.OUT)
GPIO.setup(FAN_IN2, GPIO.OUT)
def fan_on():
    GPIO.output(FAN_IN1, GPIO.HIGH)
    GPIO.output(FAN_IN2, GPIO.LOW)

def fan_off():
    GPIO.output(FAN_IN1, GPIO.LOW)
    GPIO.output(FAN_IN2, GPIO.LOW)

# Light PWM setup
GPIO.setup(LIGHT_PWM_PIN, GPIO.OUT)
light_pwm = GPIO.PWM(LIGHT_PWM_PIN, 100)  # 100Hz
light_pwm.start(0)

def set_light_duty(duty):
    duty = max(0, min(100, duty))
    light_pwm.ChangeDutyCycle(duty)
    return duty

# Voltage reading (placeholder; replace with ADC for analog)
GPIO.setup(VOLTAGE_PIN, GPIO.IN)
def read_voltage():
    raw = GPIO.input(VOLTAGE_PIN)  # Digital placeholder; use ADC for real sensor
    voltage = raw * VOLTAGE_SCALE  # Adjust for actual sensor
    return round(voltage, 2)

# TTS function
def speak(text):
    filename = f"speech_{int(time.time())}.mp3"
    tts = gTTS(text=text, lang="en", tld="co.uk", slow=False)  # British accent for techy vibe
    tts.save(filename)
    pygame.mixer.init()
    pygame.mixer.music.load(filename)
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy():
        time.sleep(0.1)
    os.remove(filename)

# STT function
recognizer = sr.Recognizer()
mic = sr.Microphone()

def listen_command():
    with mic as source:
        recognizer.adjust_for_ambient_noise(source, duration=1)
        try:
            audio = recognizer.listen(source, timeout=5, phrase_time_limit=5)
            return recognizer.recognize_google(audio).lower()
        except sr.UnknownValueError:
            speak(random.choice(["Unable to parse your command, please repeat.", "Command not recognized. Could you clarify?"]))
            return None
        except sr.RequestError:
            speak("Connection to speech service failed. Please ensure network stability.")
            return None

# Smart rules and state
last_presence_time = datetime.now()
fan_status = False
light_duty = 0
presence_detected = False
responses = {
    "fan_on": [
        "Initiating airflow sequence. Fan activated.",
        "Engaging cooling protocol. Fan is now operational.",
        "Fan online. Preparing optimal classroom environment."
    ],
    "fan_off": [
        "Deactivating fan to conserve energy reserves.",
        "Fan disengaged. System entering low-power mode.",
        "Fan shutdown complete. Awaiting further directives."
    ],
    "light_dim": [
        "Reducing illumination intensity for energy efficiency.",
        "Dimming lights to optimize ambiance.",
        "Adjusting light output to conserve power."
    ],
    "light_bright": [
        "Enhancing illumination for optimal visibility.",
        "Increasing light intensity to brighten the room.",
        "Boosting light output for a vibrant classroom."
    ],
    "status": [
        "System diagnostics: Temperature at {temp} degrees Celsius, humidity at {hum} percent, light level at {light} percent, proximity at {dist} centimeters, voltage at {volt} volts, fan {'active' if fan else 'inactive'}, illumination at {duty} percent.",
        "Status report: Environmental temperature is {temp}°C, humidity {hum}%, ambient light {light}%, proximity {dist}cm, voltage {volt}V, fan {'on' if fan else 'off'}, lights at {duty}%.",
        "Current metrics: {temp}°C temperature, {hum}% humidity, {light}% light, {dist}cm distance, {volt}V power, fan {'engaged' if fan else 'disengaged'}, lights at {duty}%."
    ],
    "presence": [
        "Human presence confirmed. Activating environmental controls.",
        "Classroom unoccupied. Switching to energy-saving mode."
    ],
    "welcome": [
        "Greetings. Green JARVIS online, ready to optimize your classroom environment.",
        "System initialized. Awaiting your commands to enhance learning conditions."
    ]
}

# Sensor loop
def sensor_loop(root, labels):
    global last_presence_time, fan_status, light_duty, presence_detected
    speak(random.choice(responses["welcome"]))  # Welcome message on startup
    while True:
        try:
            # Read sensors
            temp = dht_device.temperature or 0
            hum = dht_device.humidity or 0
            light_percent = read_ldr()
            dist = get_distance()
            volt = read_voltage()

            # Presence detection
            new_presence = dist < DISTANCE_THRESHOLD
            if new_presence and not presence_detected:
                speak(responses["presence"][0])
                presence_detected = True
            elif not new_presence and presence_detected:
                presence_detected = False
                speak(responses["presence"][1])

            if presence_detected:
                last_presence_time = datetime.now()

            # Smart rules: lights
            target_duty = 30 if light_percent > LIGHT_THRESHOLD else 80
            if target_duty != light_duty:
                set_light_duty(target_duty)
                light_duty = target_duty
                speak(random.choice(responses["light_dim" if target_duty == 30 else "light_bright"]))

            # Smart rules: fan
            if presence_detected or temp > TEMP_HIGH_THRESHOLD:
                if not fan_status:
                    fan_on()
                    fan_status = True
                    speak(random.choice(responses["fan_on"]))
            elif datetime.now() - last_presence_time > NO_MOTION_TIMEOUT:
                if fan_status:
                    fan_off()
                    fan_status = False
                    speak(random.choice(responses["fan_off"]))

            # Update GUI
            root.after(0, lambda: (
                labels["temp"].config(text=f"Temperature: {temp:.1f}°C"),
                labels["hum"].config(text=f"Humidity: {hum}%"),
                labels["light"].config(text=f"Light Level: {light_percent}%"),
                labels["dist"].config(text=f"Proximity: {dist} cm"),
                labels["volt"].config(text=f"Voltage: {volt} V"),
                labels["fan"].config(text=f"Fan: {'On' if fan_status else 'Off'}"),
                labels["lights"].config(text=f"Illumination: {light_duty}%")
            ))

            time.sleep(1)

        except RuntimeError as e:
            print(f"DHT error: {e}")
            time.sleep(2)
        except Exception as e:
            print(f"Sensor error: {e}")
            speak("Warning: Sensor data retrieval issue detected. Retrying.")
            time.sleep(2)

# Voice loop
def voice_loop(labels):
    global fan_status, light_duty
    while True:
        command = listen_command()
        if command:
            if "turn on fan" in command:
                fan_on()
                fan_status = True
                speak(random.choice(responses["fan_on"]))
                labels["fan"].config(text="Fan: On")
            elif "turn off fan" in command:
                fan_off()
                fan_status = False
                speak(random.choice(responses["fan_off"]))
                labels["fan"].config(text="Fan: Off")
            elif "dim lights" in command:
                light_duty = set_light_duty(max(0, light_duty - 10))
                speak(random.choice(responses["light_dim"]))
                labels["lights"].config(text=f"Illumination: {light_duty}%")
            elif "brighten lights" in command:
                light_duty = set_light_duty(min(100, light_duty + 10))
                speak(random.choice(responses["light_bright"]))
                labels["lights"].config(text=f"Illumination: {light_duty}%")
            elif "status" in command:
                temp = dht_device.temperature or 'N/A'
                hum = dht_device.humidity or 'N/A'
                light = read_ldr()
                dist = get_distance()
                volt = read_voltage()
                status_text = random.choice(responses["status"]).format(
                    temp=temp, hum=hum, light=light, dist=dist, volt=volt, fan=fan_status, duty=light_duty
                )
                speak(status_text)
        time.sleep(0.1)

# Tkinter GUI setup
def main():
    root = tk.Tk()
    root.title("Green JARVIS")
    root.geometry("500x400")
    root.configure(bg="#1e1e2e")  # Dark background
    sv_ttk.set_theme("dark")  # Modern dark theme

    # Styling
    style = ttk.Style()
    style.configure("TLabel", font=("Segoe UI", 12), background="#1e1e2e", foreground="#cdd6f4")
    style.configure("TFrame", background="#1e1e2e")

    # Title
    title = ttk.Label(root, text="Green JARVIS", font=("Segoe UI", 20, "bold"), foreground="#a6e3a1")
    title.pack(pady=10)

    # Frame for sensor data
    frame = ttk.Frame(root)
    frame.pack(pady=10, padx=10, fill=tk.BOTH, expand=True)

    # Sensor labels
    labels = {
        "temp": ttk.Label(frame, text="Temperature: --°C"),
        "hum": ttk.Label(frame, text="Humidity: --%"),
        "light": ttk.Label(frame, text="Light Level: --%"),
        "dist": ttk.Label(frame, text="Proximity: -- cm"),
        "volt": ttk.Label(frame, text="Voltage: -- V"),
        "fan": ttk.Label(frame, text="Fan: Off"),
        "lights": ttk.Label(frame, text="Illumination: --%")
    }
    for label in labels.values():
        label.pack(anchor="w", pady=5, padx=10)

    # Status indicator
    status_frame = ttk.Frame(root)
    status_frame.pack(pady=10)
    status_label = ttk.Label(status_frame, text="Status: Operational", font=("Segoe UI", 10), foreground="#94e2d5")
    status_label.pack()

    # Start threads
    sensor_thread = threading.Thread(target=sensor_loop, args=(root, labels), daemon=True)
    sensor_thread.start()
    voice_thread = threading.Thread(target=voice_loop, args=(labels,), daemon=True)
    voice_thread.start()

    # Handle window close
    def on_closing():
        print("Shutting down Green JARVIS.")
        fan_off()
        light_pwm.stop()
        GPIO.cleanup()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_closing)
    root.mainloop()

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Shutting down Green JARVIS.")
        fan_off()
        light_pwm.stop()
        GPIO.cleanup()
