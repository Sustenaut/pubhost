Feature: pubhost terraform imports and ownership keep a plan to what its stack may change
  terraform.yml runs both on the saved plan's JSON before it applies. `imports`
  lets a plan that imports do nothing else, so a stack adopts exactly what is
  there. `ownership` reads the stack's ownership file, which gives addresses to
  repositories and to moves in flight, and fails a plan that changes what is
  not its own, so two pull requests never change the same resources at once.

  Background:
    Given a scratch directory
    And the program under test is "pubhost"
    And a file "ownership.json" holding:
      """
      {"version": 1,
       "owners": [
         {"address": "google_monitoring_alert_policy.sla_uptime[\"auth\"]",
          "owner": "Example/auth", "state": "moving", "move": "sla-auth"},
         {"address": "google_monitoring_alert_policy.sla_uptime[\"maps\"]",
          "owner": "Example/maps", "state": "moved"},
         {"address": "google_storage_bucket.data_*", "owner": "Example/data", "state": "owned"},
         {"address": "google_monitoring_*", "owner": "Example/infra", "state": "owned"}]}
      """

  Scenario: A plan that only imports, changing nothing, passes
    Given a file "plan.json" holding:
      """
      {"resource_changes": [
        {"address": "google_monitoring_uptime_check_config.auth",
         "change": {"actions": ["no-op"], "importing": {"id": "projects/p/uptimeCheckConfigs/auth"}}},
        {"address": "google_storage_bucket.backups", "change": {"actions": ["no-op"]}}]}
      """
    When I run "pubhost terraform imports plan.json"
    Then it succeeds
    And it prints "This plan imports 1 and changes nothing else."

  Scenario: A plan that imports and also creates fails
    Given a file "plan.json" holding:
      """
      {"resource_changes": [
        {"address": "google_monitoring_uptime_check_config.auth",
         "change": {"actions": ["no-op"], "importing": {"id": "projects/p/uptimeCheckConfigs/auth"}}},
        {"address": "google_storage_bucket.extra", "change": {"actions": ["create"]}}]}
      """
    When I run "pubhost terraform imports plan.json"
    Then it fails
    And stderr mentions "also changes google_storage_bucket.extra (create)"
    And stderr mentions "a plan that imports must change nothing else"

  Scenario: An import that would change what it imports fails
    Given a file "plan.json" holding:
      """
      {"resource_changes": [
        {"address": "google_monitoring_alert_policy.auth",
         "change": {"actions": ["update"], "importing": {"id": "projects/p/alertPolicies/1"}}}]}
      """
    When I run "pubhost terraform imports plan.json"
    Then it fails
    And stderr mentions "also changes google_monitoring_alert_policy.auth (import and update)"

  Scenario: A plan with no import passes, whatever else it does
    Given a file "plan.json" holding:
      """
      {"resource_changes": [
        {"address": "google_storage_bucket.extra", "change": {"actions": ["create"]}}]}
      """
    When I run "pubhost terraform imports plan.json"
    Then it succeeds
    And it prints "This plan imports nothing."

  Scenario: A stack changes what it owns, and what no entry names
    Given a file "plan.json" holding:
      """
      {"resource_changes": [
        {"address": "google_monitoring_alert_policy.sla_heartbeat[\"x/y\"]", "change": {"actions": ["update"]}},
        {"address": "google_pubsub_topic.incidents[0]", "change": {"actions": ["create"]}},
        {"address": "google_monitoring_alert_policy.sla_uptime[\"auth\"]", "change": {"actions": ["no-op"]}}]}
      """
    When I run "pubhost terraform ownership plan.json --ownership ownership.json --repository Example/infra"
    Then it succeeds
    And it prints "Every change in this plan is Example/infra's to make."

  Scenario: A change to another repository's resource fails
    Given a file "plan.json" holding:
      """
      {"resource_changes": [
        {"address": "google_storage_bucket.data_store", "change": {"actions": ["create"]}}]}
      """
    When I run "pubhost terraform ownership plan.json --ownership ownership.json --repository Example/infra"
    Then it fails
    And stderr mentions "google_storage_bucket.data_store (create): Example/data owns google_storage_bucket.data_*"

  Scenario: A moving resource is changed only by its own move
    Given a file "plan.json" holding:
      """
      {"resource_changes": [
        {"address": "google_monitoring_alert_policy.sla_uptime[\"auth\"]", "change": {"actions": ["update"]}}]}
      """
    When I run "pubhost terraform ownership plan.json --ownership ownership.json --repository Example/infra"
    Then it fails
    And stderr mentions "is moving to Example/auth by the move sla-auth, and only that move's pull requests may change it"

  Scenario: The move itself forgets what it moves
    Given a file "plan.json" holding:
      """
      {"resource_changes": [
        {"address": "google_monitoring_alert_policy.sla_uptime[\"auth\"]", "change": {"actions": ["forget"]}}]}
      """
    When I run "pubhost terraform ownership plan.json --ownership ownership.json --repository Example/infra --move sla-auth"
    Then it succeeds
    And it prints "under the move sla-auth."

  Scenario: Another move may not forget it
    Given a file "plan.json" holding:
      """
      {"resource_changes": [
        {"address": "google_monitoring_alert_policy.sla_uptime[\"auth\"]", "change": {"actions": ["forget"]}}]}
      """
    When I run "pubhost terraform ownership plan.json --ownership ownership.json --repository Example/infra --move sla-maps"
    Then it fails
    And stderr mentions "only a move releases an address"

  Scenario: Forgetting what no move releases fails
    Given a file "plan.json" holding:
      """
      {"resource_changes": [
        {"address": "google_pubsub_topic.incidents[0]", "change": {"actions": ["forget"]}}]}
      """
    When I run "pubhost terraform ownership plan.json --ownership ownership.json --repository Example/infra"
    Then it fails
    And stderr mentions "only a move releases an address, and no move under this change lists it as moving"

  Scenario: A resource that has moved is not added back
    Given a file "plan.json" holding:
      """
      {"resource_changes": [
        {"address": "google_monitoring_alert_policy.sla_uptime[\"maps\"]", "change": {"actions": ["create"]}}]}
      """
    When I run "pubhost terraform ownership plan.json --ownership ownership.json --repository Example/infra"
    Then it fails
    And stderr mentions "has moved to Example/maps"

  Scenario: A move out of a for_each is checked at its old address too
    Given a file "plan.json" holding:
      """
      {"resource_changes": [
        {"address": "google_monitoring_alert_policy.sla_uptime_auth",
         "previous_address": "google_monitoring_alert_policy.sla_uptime[\"auth\"]",
         "change": {"actions": ["no-op"]}}]}
      """
    When I run "pubhost terraform ownership plan.json --ownership ownership.json --repository Example/infra"
    Then it fails
    And stderr mentions "moved from google_monitoring_alert_policy.sla_uptime[\"auth\"]"

  Scenario: An ownership file that is not version 1 stops the check
    Given a file "bad.json" holding:
      """
      {"version": 2, "owners": []}
      """
    And a file "plan.json" holding:
      """
      {"resource_changes": []}
      """
    When I run "pubhost terraform ownership plan.json --ownership bad.json --repository Example/infra"
    Then it fails
    And stderr mentions "version must be 1"

  Scenario: A moving entry names its move
    Given a file "bad.json" holding:
      """
      {"version": 1, "owners": [{"address": "a.b", "owner": "Example/x", "state": "moving"}]}
      """
    And a file "plan.json" holding:
      """
      {"resource_changes": []}
      """
    When I run "pubhost terraform ownership plan.json --ownership bad.json --repository Example/infra"
    Then it fails
    And stderr mentions "a moving address names its move"
