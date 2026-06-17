"""
RingCentral to monday.com Call Reporting Webhook
"""

from flask import Flask, request, jsonify
import requests
import os
from datetime import datetime
from collections import defaultdict

app = Flask(__name__)

MONDAY_API_KEY = os.environ.get('MONDAY_API_KEY', 'YOUR_MONDAY_API_KEY')
MONDAY_BOARD_ID = '18418248686'

COLUMNS = {
    'date': 'date_mm4dn4s8',
    'incoming_calls': 'numeric_mm4d4c17',
    'outgoing_calls': 'numeric_mm4dvm04',
    'missed_calls': 'numeric_mm4dccde',
    'voicemail_percent': 'numeric_mm4dh2z5',
    'user': 'multiple_person_mm4dhqzj'
}

call_data = defaultdict(lambda: {
    'incoming': 0,
    'outgoing': 0,
    'missed': 0,
    'voicemail': 0
})


def monday_api_call(query, variables=None):
    url = "https://api.monday.com/v2"
    headers = {
        "Authorization": MONDAY_API_KEY,
        "Content-Type": "application/json"
    }
    data = {"query": query}
    if variables:
        data["variables"] = variables
    
    response = requests.post(url, json=data, headers=headers)
    return response.json()


def get_or_create_user_item(user_email, user_name, date_str):
    query = """
    query ($boardId: ID!) {
        boards(ids: [$boardId]) {
            items_page {
                items {
                    id
                    name
                }
            }
        }
    }
    """
    
    result = monday_api_call(query, {"boardId": int(MONDAY_BOARD_ID)})
    
    if result.get('data', {}).get('boards'):
        items = result['data']['boards'][0]['items_page']['items']
        for item in items:
            if user_name in item['name'] and date_str in item['name']:
                return item['id']
    
    create_query = """
    mutation ($boardId: ID!, $itemName: String!) {
        create_item(board_id: $boardId, item_name: $itemName) {
            id
        }
    }
    """
    
    item_name = f"{user_name} - {date_str}"
    result = monday_api_call(create_query, {
        "boardId": int(MONDAY_BOARD_ID),
        "itemName": item_name
    })
    
    return result['data']['create_item']['id']


def update_monday_item(item_id, call_stats, date_str):
    total_calls = call_stats['incoming'] + call_stats['outgoing']
    voicemail_percent = 0
    if total_calls > 0:
        voicemail_percent = round((call_stats['voicemail'] / total_calls) * 100, 2)
    
    column_values = {
        COLUMNS['date']: {"date": date_str},
        COLUMNS['incoming_calls']: str(call_stats['incoming']),
        COLUMNS['outgoing_calls']: str(call_stats['outgoing']),
        COLUMNS['missed_calls']: str(call_stats['missed']),
        COLUMNS['voicemail_percent']: str(voicemail_percent)
    }
    
    mutation = """
    mutation ($boardId: ID!, $itemId: ID!, $columnValues: JSON!) {
        change_multiple_column_values(
            board_id: $boardId,
            item_id: $itemId,
            column_values: $columnValues
        ) {
            id
        }
    }
    """
    
    monday_api_call(mutation, {
        "boardId": int(MONDAY_BOARD_ID),
        "itemId": int(item_id),
        "columnValues": str(column_values).replace("'", '"')
    })


def process_call_event(event_data):
    try:
        body = event_data.get('body', {})
        parties = body.get('parties', [])
        
        if not parties:
            return
        
        for party in parties:
            direction = party.get('direction', '')
            status = party.get('status', {}).get('code', '')
            
            owner = party.get('owner', {})
            user_name = owner.get('name', 'Unknown User')
            user_email = owner.get('extensionNumber', 'unknown')
            
            today = datetime.now().strftime('%Y-%m-%d')
            user_key = f"{user_email}_{today}"
            
            if direction == 'Inbound':
                call_data[user_key]['incoming'] += 1
                if status == 'Disconnected' and party.get('missedCall'):
                    call_data[user_key]['missed'] += 1
                if status == 'VoiceMail':
                    call_data[user_key]['voicemail'] += 1
            elif direction == 'Outbound':
                call_data[user_key]['outgoing'] += 1
            
            item_id = get_or_create_user_item(user_email, user_name, today)
            update_monday_item(item_id, call_data[user_key], today)
            
    except Exception as e:
        print(f"Error processing call event: {str(e)}")


@app.route('/webhook', methods=['POST', 'GET'])
def webhook():
    if request.method == 'GET':
        validation_token = request.headers.get('Validation-Token')
        if validation_token:
            return jsonify({"validation_token": validation_token}), 200
    
    if request.method == 'POST':
        event_data = request.json
        process_call_event(event_data)
        return jsonify({"status": "success"}), 200
    
    return jsonify({"error": "Method not allowed"}), 405


@app.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "healthy", "service": "RingCentral-Monday Webhook"}), 200


@app.route('/', methods=['GET'])
def home():
    return jsonify({
        "service": "RingCentral to monday.com Call Reporting",
        "status": "running",
        "endpoints": {
            "webhook": "/webhook",
            "health": "/health"
        }
    }), 200


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
