"""The Amazon Connect contact flow for an escalation call (Amazon Connect flow language, 2019-10-30).

    set the Polly voice (Kajal: Hindi and Indian English)
      → speak the script Suraksha attached to the call ($.Attributes.suraksha_script)
      → if an acknowledgement is wanted: "press 1 if you can go now"
            1 → invoke the acknowledgement Lambda (lambda_connect.handler) → thank them
            anything else / silence → repeat the script once
      → hang up

The script, its language and the signed reply token travel as contact attributes set by
`StartOutboundVoiceContact` (suraksha/notify/aws_channels.py).
"""

from __future__ import annotations

from typing import Any

PRESS_ONE = "जा सकते हैं तो 1 दबाइए। If you can go to her now, press 1."
THANKS = "धन्यवाद। उन्हें बता दिया जाएगा कि आप आ रहे हैं। Thank you, she will be told you are on your way."


def definition(ack_lambda_arn: str) -> dict[str, Any]:
    return {
        "Version": "2019-10-30",
        "StartAction": "voice",
        "Metadata": {"name": "Suraksha escalation call"},
        "Actions": [
            {
                "Identifier": "voice",
                "Type": "UpdateContactTextToSpeechVoice",
                "Parameters": {"TextToSpeechVoice": "Kajal"},
                "Transitions": {"NextAction": "speak"},
            },
            {
                "Identifier": "speak",
                "Type": "MessageParticipant",
                "Parameters": {"Text": "$.Attributes.suraksha_script"},
                "Transitions": {
                    "NextAction": "wants-ack",
                    "Errors": [{"NextAction": "hangup", "ErrorType": "NoMatchingError"}],
                },
            },
            {
                "Identifier": "wants-ack",
                "Type": "Compare",
                "Parameters": {"ComparisonValue": "$.Attributes.suraksha_wants_ack"},
                "Transitions": {
                    "NextAction": "repeat",
                    "Conditions": [{"NextAction": "ask", "Condition": {"Operator": "Equals", "Operands": ["true"]}}],
                    "Errors": [{"NextAction": "repeat", "ErrorType": "NoMatchingCondition"}],
                },
            },
            {
                "Identifier": "ask",
                "Type": "GetParticipantInput",
                "Parameters": {"Text": PRESS_ONE, "StoreInput": "False", "InputTimeLimitSeconds": "8"},
                "Transitions": {
                    "NextAction": "repeat",
                    "Conditions": [{"NextAction": "ack", "Condition": {"Operator": "Equals", "Operands": ["1"]}}],
                    "Errors": [
                        {"NextAction": "repeat", "ErrorType": "InputTimeLimitExceeded"},
                        {"NextAction": "repeat", "ErrorType": "NoMatchingCondition"},
                        {"NextAction": "repeat", "ErrorType": "NoMatchingError"},
                    ],
                },
            },
            {
                "Identifier": "ack",
                "Type": "InvokeLambdaFunction",
                "Parameters": {
                    "LambdaFunctionARN": ack_lambda_arn,
                    "InvocationTimeLimitSeconds": "8",
                    "LambdaInvocationAttributes": {"digits": "1"},
                    "ResponseValidation": {"ResponseType": "STRING_MAP"},
                },
                "Transitions": {
                    "NextAction": "thanks",
                    "Errors": [{"NextAction": "repeat", "ErrorType": "NoMatchingError"}],
                },
            },
            {
                "Identifier": "thanks",
                "Type": "MessageParticipant",
                "Parameters": {"Text": THANKS},
                "Transitions": {
                    "NextAction": "hangup",
                    "Errors": [{"NextAction": "hangup", "ErrorType": "NoMatchingError"}],
                },
            },
            {
                "Identifier": "repeat",
                "Type": "MessageParticipant",
                "Parameters": {"Text": "$.Attributes.suraksha_script"},
                "Transitions": {
                    "NextAction": "hangup",
                    "Errors": [{"NextAction": "hangup", "ErrorType": "NoMatchingError"}],
                },
            },
            {"Identifier": "hangup", "Type": "DisconnectParticipant", "Parameters": {}, "Transitions": {}},
        ],
    }
