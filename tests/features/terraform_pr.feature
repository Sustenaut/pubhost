Feature: pubhost terraform moves and release check a pull request's files against the ownership file
  terraform.yml checks the real plan, but only after a merge, when a refusal
  stops every later apply of the stack. These read the pull request's files
  instead, with no credentials and no state, so a change to what another
  repository or another move holds is stopped before it merges, and a move's
  release waits until the target has deployed the imports.

  Background:
    Given a scratch directory
    And the program under test is "pubhost"
    And a git repository
    And a file "ownership.json" holding:
      """
      {"version": 1,
       "owners": [
         {"address": "example_alert.uptime[\"auth\"]", "owner": "Example/auth", "state": "moving",
          "move": "sla-auth", "to": "module.sla.example_alert.uptime[\"auth\"]", "id": "projects/p/alertPolicies/1"},
         {"address": "example_bucket.data*", "owner": "Example/data", "state": "owned"},
         {"address": "example_*", "owner": "Example/infra", "state": "owned"}]}
      """
    And a file "infra/main.tf" holding:
      """
      resource "example_alert" "uptime" {
        for_each = var.services
        name     = each.key
      }

      resource "example_topic" "incidents" {
        name = "incidents"
      }
      """
    And a commit tagged "base"

  Scenario: A change to the stack's own resource passes
    Given a file "infra/main.tf" holding:
      """
      resource "example_alert" "uptime" {
        for_each = var.services
        name     = each.key
      }

      resource "example_topic" "incidents" {
        name = "incidents-renamed"
      }
      """
    And a commit tagged "head"
    When I run "pubhost terraform moves base head --ownership ownership.json --repository Example/infra"
    Then it succeeds
    And it prints "This change touches only what is Example/infra's."

  Scenario: Changing a resource block touches every instance, a moving one included
    Given a file "infra/main.tf" holding:
      """
      resource "example_alert" "uptime" {
        for_each = var.services
        name     = "${each.key} is down"
      }

      resource "example_topic" "incidents" {
        name = "incidents"
      }
      """
    And a commit tagged "head"
    When I run "pubhost terraform moves base head --ownership ownership.json --repository Example/infra"
    Then it fails
    And stderr mentions "changes resource example_alert.uptime: example_alert.uptime[\"auth\"] is moving to Example/auth by the move sla-auth"

  Scenario: The move's own pull request may change it
    Given a file "infra/main.tf" holding:
      """
      resource "example_alert" "uptime" {
        for_each = var.services
        name     = "${each.key} is down"
      }

      resource "example_topic" "incidents" {
        name = "incidents"
      }
      """
    And a commit tagged "head"
    When I run "pubhost terraform moves base head --ownership ownership.json --repository Example/infra --move sla-auth"
    Then it succeeds

  Scenario: Adding a resource another repository owns fails
    Given a file "infra/data.tf" holding:
      """
      resource "example_bucket" "data_store" {
        name = "store"
      }
      """
    And a commit tagged "head"
    When I run "pubhost terraform moves base head --ownership ownership.json --repository Example/infra"
    Then it fails
    And stderr mentions "adds resource example_bucket.data_store: Example/data owns example_bucket.data*"

  Scenario: A removed block outside a move fails
    Given a file "infra/moves.tf" holding:
      """
      removed {
        from = example_topic.incidents
        lifecycle {
          destroy = false
        }
      }
      """
    And a commit tagged "head"
    When I run "pubhost terraform moves base head --ownership ownership.json --repository Example/infra"
    Then it fails
    And stderr mentions "only a move releases an address"

  Scenario: An address a block writes as an expression fails closed
    Given a file "infra/moves.tf" holding:
      """
      import {
        for_each = var.ids
        to       = example_topic.incidents[each.key]
        id       = each.value
      }
      """
    And a commit tagged "head"
    When I run "pubhost terraform moves base head --ownership ownership.json --repository Example/infra"
    Then it fails
    And stderr mentions "cannot read the import block's address"

  Scenario: The release forgets exactly what the target's deployed files import
    Given a file "infra/moves.tf" holding:
      """
      removed {
        from = example_alert.uptime["auth"]
        lifecycle {
          destroy = false
        }
      }
      """
    And a commit tagged "head"
    And a file "target/infra/imports.tf" holding:
      """
      import {
        to = module.sla.example_alert.uptime["auth"]
        id = "projects/p/alertPolicies/1"
      }
      """
    When I run "pubhost terraform release base head --ownership ownership.json --move sla-auth --target target"
    Then it succeeds
    And it prints "The move sla-auth releases 1, and the target's deployed commit imports each."

  Scenario: A release before the target has imported fails
    Given a file "infra/moves.tf" holding:
      """
      removed {
        from = example_alert.uptime["auth"]
        lifecycle {
          destroy = false
        }
      }
      """
    And a commit tagged "head"
    And a file "target/infra/main.tf" holding:
      """
      resource "example_topic" "other" {
        name = "other"
      }
      """
    When I run "pubhost terraform release base head --ownership ownership.json --move sla-auth --target target"
    Then it fails
    And stderr mentions "the target's deployed files do not import module.sla.example_alert.uptime[\"auth\"] as projects/p/alertPolicies/1"

  Scenario: A release that forgets more than its move lists fails
    Given a file "infra/moves.tf" holding:
      """
      removed {
        from = example_alert.uptime["auth"]
        lifecycle {
          destroy = false
        }
      }

      removed {
        from = example_topic.incidents
        lifecycle {
          destroy = false
        }
      }
      """
    And a commit tagged "head"
    And a file "target/infra/imports.tf" holding:
      """
      import {
        to = module.sla.example_alert.uptime["auth"]
        id = "projects/p/alertPolicies/1"
      }
      """
    When I run "pubhost terraform release base head --ownership ownership.json --move sla-auth --target target"
    Then it fails
    And stderr mentions "removes example_topic.incidents, which the move sla-auth does not list"

  Scenario: A release fails when the target imported another resource under the address
    Given a file "infra/moves.tf" holding:
      """
      removed {
        from = example_alert.uptime["auth"]
        lifecycle {
          destroy = false
        }
      }
      """
    And a commit tagged "head"
    And a file "target/infra/imports.tf" holding:
      """
      import {
        to = module.sla.example_alert.uptime["auth"]
        id = "projects/p/alertPolicies/2"
      }
      """
    When I run "pubhost terraform release base head --ownership ownership.json --move sla-auth --target target"
    Then it fails
    And stderr mentions "do not import module.sla.example_alert.uptime[\"auth\"] as projects/p/alertPolicies/1"

  Scenario: A move cannot start without what its release checks
    Given a file "ownership.json" holding:
      """
      {"version": 1,
       "owners": [
         {"address": "example_alert.uptime*", "owner": "Example/auth", "state": "moving", "move": "sla-auth"},
         {"address": "example_*", "owner": "Example/infra", "state": "owned"}]}
      """
    And a commit tagged "head"
    When I run "pubhost terraform moves base head --ownership ownership.json --repository Example/infra"
    Then it fails
    And stderr mentions "the ownership file lists example_alert.uptime* as moving by sla-auth without a literal address, its `to` in the target stack and the resource's `id`"

  Scenario: A release may name the whole resource, as Terraform's removed block must
    Given a file "infra/main.tf" holding:
      """
      resource "example_topic" "incidents" {
        name = "incidents"
      }
      """
    And a file "infra/moves.tf" holding:
      """
      removed {
        from = example_alert.uptime
        lifecycle {
          destroy = false
        }
      }
      """
    And a commit tagged "head"
    And a file "target/infra/imports.tf" holding:
      """
      import {
        to = module.sla.example_alert.uptime["auth"]
        id = "projects/p/alertPolicies/1"
      }
      """
    When I run "pubhost terraform release base head --ownership ownership.json --move sla-auth --target target"
    Then it succeeds
    And it prints "The move sla-auth releases 1, and the target's deployed commit imports each."

  Scenario: The move's pull request may forget the whole resource its entries name
    Given a file "infra/main.tf" holding:
      """
      resource "example_topic" "incidents" {
        name = "incidents"
      }
      """
    And a file "infra/moves.tf" holding:
      """
      removed {
        from = example_alert.uptime
        lifecycle {
          destroy = false
        }
      }
      """
    And a commit tagged "head"
    When I run "pubhost terraform moves base head --ownership ownership.json --repository Example/infra --move sla-auth"
    Then it succeeds

  Scenario: Forgetting a whole resource outside its move fails
    Given a file "infra/main.tf" holding:
      """
      resource "example_topic" "incidents" {
        name = "incidents"
      }
      """
    And a file "infra/moves.tf" holding:
      """
      removed {
        from = example_alert.uptime
        lifecycle {
          destroy = false
        }
      }
      """
    And a commit tagged "head"
    When I run "pubhost terraform moves base head --ownership ownership.json --repository Example/infra"
    Then it fails
    And stderr mentions "removed from example_alert.uptime: only a move releases an address"

  Scenario: Forgetting a whole resource that another repository owns part of fails
    Given a file "infra/data.tf" holding:
      """
      removed {
        from = example_bucket.data_store
        lifecycle {
          destroy = false
        }
      }
      """
    And a commit tagged "head"
    When I run "pubhost terraform moves base head --ownership ownership.json --repository Example/infra --move sla-auth"
    Then it fails
    And stderr mentions "removed from example_bucket.data_store: only a move releases an address"

  Scenario: Forgetting a whole resource fails when the stack keeps one of its instances
    Given a file "ownership.json" holding:
      """
      {"version": 1,
       "owners": [
         {"address": "example_alert.uptime[\"auth\"]", "owner": "Example/auth", "state": "moving",
          "move": "sla-auth", "to": "module.sla.example_alert.uptime[\"auth\"]", "id": "projects/p/alertPolicies/1"},
         {"address": "example_alert.uptime[\"maps\"]", "owner": "Example/infra", "state": "owned"}]}
      """
    And a file "infra/main.tf" holding:
      """
      resource "example_topic" "incidents" {
        name = "incidents"
      }
      """
    And a file "infra/moves.tf" holding:
      """
      removed {
        from = example_alert.uptime
        lifecycle {
          destroy = false
        }
      }
      """
    And a commit tagged "head"
    When I run "pubhost terraform moves base head --ownership ownership.json --repository Example/infra --move sla-auth"
    Then it fails
    And stderr mentions "removed from example_alert.uptime: only a move releases an address"
