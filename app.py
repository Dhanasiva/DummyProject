import google.generativeai as genai
import os
import requests
from flask import Flask, request, jsonify, render_template
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

# ✅ Dictionary to store session states
user_sessions = {}

# Store booked appointments
booked_appointments = []

# Configure Google Gemini API Key
genai.configure(api_key=os.getenv("GENAI_API_KEY"))
def get_user_location():
    """
    Get user's location using OpenStreetMap Nominatim API.
    - If the frontend provides latitude and longitude, use that.
    - If not, use an IP-based geolocation service as fallback.
    """
    try:
        # Use an IP-based geolocation API as a fallback
        response = requests.get("https://ipinfo.io/json")
        if response.status_code == 200:
            data = response.json()
            loc = data.get("loc")  # Format: "latitude,longitude"
            if loc:
                latitude, longitude = map(float, loc.split(","))
                return latitude, longitude
    except Exception as e:
        print("Error fetching location:", str(e))
    
    return None  # If location fetching fails
def get_ai_response(user_message, session_id):
    try:
        user_message = user_message.strip().lower()

        # ✅ Restart session if needed
        if user_message in ["restart", "new session", "start over"]:
            user_sessions.pop(session_id, None)
            return "Session reset. I'm here to help! What is it i can help you with?"

        # ✅ Initialize session if not exists
        if session_id not in user_sessions:
            user_sessions[session_id] = {"step": "ask_symptoms", "symptoms": "", "severity": ""}
            return "I'm sorry to hear that your pet is unwell. Can you describe the symptoms?"

        session = user_sessions[session_id]

        # ✅ Handle symptoms input
        if session["step"] == "ask_symptoms":
            session["symptoms"] = user_message
            session["step"] = "ask_severity"
            return """On a scale of 1-5, how severe is the illness?
(1 = Mild: Minor symptoms, normal behavior)
(2 = Moderate: Noticeable discomfort but still active)
(3 = Serious: Visible distress, reduced activity)
(4 = Severe: Extreme discomfort, unable to move normally)
(5 = Critical: Life-threatening condition, needs immediate care)"""

        # ✅ Handle severity input
        if session["step"] == "ask_severity":
            if user_message.isdigit():
                severity = int(user_message)
                if 1 <= severity <= 5:
                    session["severity"] = severity
                    if severity >= 4:
                        session["step"] = "offer_vet_booking"
                        return (f"Thank you. Since you rated it {severity}/5, I recommend close monitoring. "
                                "Would you like me to book an appointment at a nearby veterinary hospital? (Yes/No)")
                    session["step"] = "suggest_treatment"
                    return "Let me suggest some treatment options for your pet...(yes/no)"
                else:
                    return "Please enter a valid number between 1 and 5 for severity."
            else:
                return "Please enter a valid number between 1 and 5 for severity."

        # ✅ Handle vet booking confirmation
        if session["step"] == "offer_vet_booking":
            if user_message in ["yes", "y"]:
                # Fetch the user's location automatically (No need for manual input)
                user_location = get_user_location()  # Function to get device location
                if not user_location:
                    return "Location access denied. Please enable location services."
                
                latitude, longitude = user_location
                vet_list = find_nearby_vet(latitude, longitude)
                
                if isinstance(vet_list, str):  # Error message returned
                    return vet_list

                session["step"] = "waiting_for_hospital_selection"
                session["vet_list"] = vet_list  # Store the fetched hospitals

                response_text = "Here are the nearby veterinary hospitals:\n"
                for i, vet in enumerate(vet_list, 1):
                    response_text += f"\n{i}. 🏥 {vet['name']}\n📍 {vet['address']}\n📞 {vet['phone']}\n"
                response_text += "\nPlease enter the number of the hospital you want to select."

                return response_text

            elif user_message in ["no", "n"]:
                user_sessions.pop(session_id, None)
                return "Okay, let me know if you need anything else!"
            else:
                return "Please answer with 'Yes' or 'No'."

        # ✅ Handle hospital selection (FIXED LOCATION ISSUE HERE)
        if session["step"] == "waiting_for_hospital_selection":
            if user_message.isdigit():
                hospital_index = int(user_message) - 1
                if 0 <= hospital_index < len(session["vet_list"]):
                    selected_vet = session["vet_list"][hospital_index]
                    session["step"] = "confirm_appointment"
                    session["selected_vet"] = selected_vet
                    return f"You selected {selected_vet['name']} at {selected_vet['address']}. Do you want to proceed with booking? (Yes/No)"
                else:
                    return "Invalid selection. Please choose a number from the list above."
            else:
                return "Please enter a valid number corresponding to the hospital selection."

        # ✅ Handle appointment confirmation
        if session["step"] == "confirm_appointment":
            if user_message in ["yes", "y"]:
                # Book the appointment
                session["step"] = "appointment_confirmed"
                booked_appointments.append({
                    "vet_name": session["selected_vet"]["name"],
                    "user_name": "User",  # Replace with actual user name if needed
                    "pet_name": "Pet",  # Replace with actual pet name if needed
                    "appointment_time": "Time",  # Replace with actual time if needed
                })
                return "Your appointment is almost done! Please complete the booking here: <a href='http://127.0.0.1:5000/book-appointment-page' target='_blank'>Book Appointment</a>"
            elif user_message in ["no", "n"]:
                session["step"] = "appointment_cancelled"
                return "Okay, let me know if you change your mind. I'm here to help!"
            else:
                return "Please answer with 'Yes' or 'No'."

        # ✅ Handle treatment suggestion (if severity < 4)
        if session["step"] == "suggest_treatment":
            symptoms = session["symptoms"]
            model = genai.GenerativeModel("gemini-1.5-pro-latest")
            response = model.generate_content(f"Suggest veterinary medication and precautions for: {symptoms}")
            user_sessions.pop(session_id)
            return response.text if response and response.text else "Sorry, I couldn't process your request."

        return "I'm not sure what you mean. Type 'restart' if you want to start over."

    except Exception as e:
        print("Gemini API Error:", str(e))
        return "Sorry, I couldn't process your request. Please try again later."



def find_nearby_vet(latitude, longitude):
    try:
        photon_url = f"https://photon.komoot.io/api/?q=veterinary&lat={latitude}&lon={longitude}&limit=5"
        photon_response = requests.get(photon_url)

        if photon_response.status_code != 200:
            return "Error: Unable to fetch data from Photon API."

        photon_data = photon_response.json()

        if "features" not in photon_data or not photon_data["features"]:
            return "No veterinary hospitals found nearby."

        vet_list = []
        for vet in photon_data["features"]:
            try:
                lat = vet["geometry"]["coordinates"][1]
                lon = vet["geometry"]["coordinates"][0]
                name = vet["properties"].get("name", "Unnamed Veterinary Hospital")
                address = vet["properties"].get("city", "Address not available")
                phone = get_vet_contact(lat, lon)

                vet_list.append({"name": name, "address": address, "phone": phone, "lat": lat, "lon": lon})
            except Exception as e:
                print("Error processing vet data:", str(e))
                continue

        return vet_list if vet_list else "No veterinary hospitals found nearby."

    except Exception as e:
        print("API Error:", str(e))
        return "Sorry, I couldn't retrieve veterinary hospitals. Please try again later."

def get_vet_contact(lat, lon):
    return f'<a href="tel:+919847583235">+91 9847583235</a>'

@app.route("/")
def home():
    return render_template("index.html")

@app.route("/chat", methods=["POST"])
def chat():
    user_message = request.json.get("message", "").strip()
    session_id = request.json.get("session_id", "default")

    if not user_message:
        return jsonify({"response": "Please enter a message."})

    response = get_ai_response(user_message, session_id)
    return jsonify({"response": response})

@app.route("/find_vet", methods=["POST"])
def find_vet():
    data = request.json
    latitude = data.get("latitude")
    longitude = data.get("longitude")

    if latitude is None or longitude is None:
        return jsonify({"response": "Location data is missing."})

    vet_list = find_nearby_vet(latitude, longitude)
    return jsonify({"response": vet_list})

@app.route("/book_appointment", methods=["POST"])
def book_appointment():
    data = request.json
    vet_name = data.get("vet_name")
    user_name = data.get("user_name")
    pet_name = data.get("pet_name")
    appointment_time = data.get("appointment_time")

    if not (vet_name and user_name and pet_name and appointment_time):
        return jsonify({"response": "Missing appointment details."})

    booked_appointments.append({"vet_name": vet_name, "user_name": user_name, "pet_name": pet_name, "appointment_time": appointment_time})
    return jsonify({"response": f"Appointment booked with {vet_name} for {pet_name} at {appointment_time}."})

@app.route("/book-appointment-page")
def book_appointment_page():
    return render_template("appointment.html")

if __name__ == "__main__":
    print("Starting Flask server...")
    app.run(debug=True, port=5001)
