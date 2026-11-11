// Suraksha base consent policies — shown to the parent on the first-run consent screen.
// Principal = who would RECEIVE or READ the information. Resource = the topic.
// Cedar semantics: an explicit forbid always overrides a permit.

@id("parent-owns-her-data")
@desc("Amma can see and manage everything Suraksha knows about her.")
permit(principal is Parent, action, resource);

@id("children-receive-updates")
@desc("Her children can get routine, mood, health and safety updates.")
permit(
  principal is Family,
  action in [
    Action::"notify_member", Action::"share_update", Action::"read_day_log",
    Action::"read_signals", Action::"read_alerts", Action::"view_dashboard",
    Action::"view_alert_detail", Action::"ask_ally"
  ],
  resource
)
when { resource in [Topic::"routine", Topic::"mood", Topic::"health", Topic::"safety"] };

@id("children-phoned-when-it-matters")
@desc("Her children's phones are rung only when Suraksha believes she needs someone now.")
permit(principal is Family, action == Action::"place_call", resource == Topic::"safety")
when { context.severity == "high" || context.severity == "critical" };

@id("children-send-notes")
@desc("Her children can send her a note through Suraksha.")
permit(principal is Family, action == Action::"send_note", resource == Topic::"self");

@id("family-told-where-she-is-in-an-emergency")
@desc("In a critical emergency her children are told where she is, so whoever is going can reach her.")
permit(
  principal is Family,
  action in [Action::"notify_member", Action::"read_alerts"],
  resource == Topic::"location"
)
when { context.severity == "critical" };

@id("conversations-stay-private")
@desc("Amma's conversations with Suraksha are never shown to anyone else.")
forbid(principal, action, resource == Topic::"conversation")
unless { principal is Parent };

@id("guard-called-only-for-an-emergency-she-cannot-answer")
@desc("The security guard downstairs can be called, and told where to go, only when Suraksha believes she is hurt and cannot answer.")
permit(
  principal is Guard,
  action in [Action::"contact_guard", Action::"notify_member", Action::"read_alerts", Action::"place_call"],
  resource
)
when {
  context.severity == "critical" &&
  resource in [Topic::"safety", Topic::"location"]
};

@id("neighbour-gets-her-own-messages")
@desc("Amma can send her neighbour an everyday message herself. Nothing about her health or mood ever goes to them.")
permit(principal is Neighbour, action == Action::"share_update", resource == Topic::"routine");

@id("neighbour-sees-only-the-emergency")
@desc("A neighbour Amma agreed to call can read what they need to help — the safety facts, nothing else.")
permit(
  principal is Neighbour,
  action in [Action::"read_alerts", Action::"view_alert_detail"],
  resource == Topic::"safety"
)
when {
  context.parent_confirmed ||
  (context.escalation_timed_out && context.severity == "critical")
};

@id("neighbour-only-with-consent")
@desc("A neighbour is contacted only if Amma says yes, or in a critical emergency when no one else responds.")
permit(principal is Neighbour, action == Action::"contact_neighbour", resource == Topic::"safety")
when {
  context.parent_confirmed ||
  (context.escalation_timed_out && context.severity == "critical")
};
