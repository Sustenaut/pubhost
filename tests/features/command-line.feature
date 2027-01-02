Feature: pubhost's command line says what each command is for, and ends with a code that says why
  It is built with pubcli, whose own suite covers what every program of ours does alike. Every
  command only reads. terraform.yml and the actions run four of its files with nothing installed,
  so those stay on the standard library, with a small command line of their own.

  Background:
    Given a scratch directory
    And the program under test is "pubhost"
    And a git repository

  Scenario: What only CI runs is not offered to a person or an LLM
    When I run "pubhost --describe"
    Then the commands are:
      | command             | writes | for         |
      | dns check           | no     | person, llm |
      | site check          | no     | person, llm |
      | terraform deletes   | no     | person, llm |
      | terraform imports   | no     | machine     |
      | terraform moves     | no     | person, llm |
      | terraform ownership | no     | machine     |
      | terraform release   | no     | machine     |

  Scenario Outline: The help of a command that reads a plan warns what a plan's JSON holds
    When I run "pubhost terraform <command> --help"
    Then it succeeds
    And it prints "every sensitive value of the plan in plain text"

    Examples:
      | command   |
      | imports   |
      | ownership |

  Scenario Outline: The exit code says what stopped a check
    Given a file "main.tf" holding "# nothing"
    And a commit tagged "base"
    And a file "ownership.json" holding "{"version": 1, "owners": []}"
    And a file "wrong.json" holding "{"version": 2}"
    And a file "list.json" holding "[]"
    And a file "odd-plan.json" holding "{"resource_changes": [1]}"
    And a file "plan.json" holding "{"resource_changes": []}"
    And a file "pubrules.json" holding "<pubrules>"
    When I run "pubhost <words>"
    Then the exit code is <code>
    And stderr mentions "<said>"

    Examples:
      | code | words                                                                                 | pubrules                 | said                                           |
      | 2    | terraform deletes base nowhere                                                        | {}                       | 'nowhere' does not name a commit               |
      | 2    | terraform imports /etc/hosts                                                          | {}                       | the plan (/etc/hosts) must be in the working   |
      | 2    | terraform ownership plan.json --ownership ownership.json --repository infra           | {}                       | --repository 'infra' is not OWNER/REPO         |
      | 2    | terraform moves base base --ownership ownership.json --repository o/r --move A_B      | {}                       | --move 'A_B' is not a move's name              |
      | 2    | site check . --url http://example.eu                                                  | {}                       | --url (http://example.eu) must be              |
      | 2    | dns check example.com                                                                 | {}                       | pubrules.json's hosting block has no zone      |
      | 65   | terraform imports list.json                                                           | {}                       | the plan                                       |
      | 65   | terraform imports odd-plan.json                                                       | {}                       | the plan is not `terraform show -json`'s       |
      | 65   | terraform ownership plan.json --ownership wrong.json --repository o/r                 | {}                       | the ownership file                             |
      | 65   | terraform release base base --ownership ownership.json --move a --target .            | {}                       | the ownership file lists nothing as moving     |
      | 66   | terraform imports nowhere.json                                                        | {}                       | the plan                                       |
      | 66   | terraform moves base base --ownership nowhere.json --repository o/r                   | {}                       | the ownership file                             |
      | 66   | site check nowhere                                                                    | {}                       | nowhere is not a directory                     |
      | 78   | site check .                                                                          | {                        | pubrules.json is not JSON                      |
      | 78   | site check .                                                                          | []                       | pubrules.json must be a JSON object            |
      | 78   | dns check example.com                                                                 | {                        | pubrules.json is not JSON                      |
      | 78   | dns check example.com                                                                 | {"hosting": {"nope": 1}} | pubrules.json's hosting has no setting nope    |

  Scenario: Outside a repository the change cannot be read
    Given the directory ".git" is removed
    When I run "pubhost terraform deletes base head"
    Then the exit code is 66
    And stderr mentions "git cannot read this directory's repository"

  Scenario Outline: The workflow and the actions run a file with no package installed
    Given a file "plan.json" holding "{"resource_changes": []}"
    And a file "ownership.json" holding "{"version": 1, "owners": []}"
    And a file "_site/index.html" holding "<html lang='en'><head><meta name='robots' content='noindex'><title>x</title></head></html>"
    And a file "main.tf" holding "# nothing"
    And a commit tagged "base"
    When a Python with no packages runs "<file>" with "<words>"
    Then it succeeds
    And it prints "<said>"

    Examples:
      | file                 | words                                                                | said                    |
      | terraform_moves.py   | imports plan.json                                                    | This plan imports       |
      | terraform_moves.py   | ownership plan.json --ownership ownership.json --repository o/r      | Every change in this    |
      | terraform_pr.py      | moves base base --ownership ownership.json --repository o/r          | This change touches     |
      | terraform_deletes.py | base base                                                            | This change deletes no  |
      | -m pubhost.site      | check _site                                                          | 1 page(s) meet          |

  Scenario Outline: A file run on its own ends with 1 when it is stopped, and says why
    When a Python with no packages runs "<file>" with "<words>"
    Then the exit code is 1
    And stderr mentions "pubhost: <said>"

    Examples:
      | file                 | words                                                             | said                                 |
      | terraform_moves.py   | imports nowhere.json                                              | the plan                             |
      | terraform_pr.py      | moves base base --ownership nowhere.json --repository o/r         | the ownership file                   |
      | terraform_deletes.py | base nowhere                                                      | 'base' does not name a commit        |
      | -m pubhost.site      | check nowhere                                                     | nowhere is not a directory           |

  Scenario Outline: A file run on its own takes what pubhost takes
    When I compare the command line of <module> with what pubhost describes
    Then "<commands>" take the same operands and options in both

    Examples:
      | module            | commands                               |
      | site              | site check                             |
      | terraform_deletes | terraform deletes                      |
      | terraform_moves   | terraform imports, terraform ownership |
      | terraform_pr      | terraform moves, terraform release     |
