---
id: T-000
titel: Korte titel
labels:
tags:
epic:
stadium:
na:
soort:
omvang:
model:
controles:
status: concept
intake: nodig
mag_wijzigen:
---
<!--
The field names and their values are read by the harness and stay as they are; only this explanation is English.

status: set it to 'klaar' (ready) when the ticket may be run. After that you do not change it any more.
intake: 'nodig' (needed) on a new ticket: before it may run, a session that only reads goes through it
        and the code, fills in soort, omvang, controles and files, and asks only what it cannot settle
        itself. The harness starts it and sets 'gedaan' (done) afterwards. A ticket without this line
        (from before the intake was required) does not need one.
labels: separated by commas; the profile can tie a starting rung to a label (e.g. networking, save).
tags: topics that have a dossier, separated by commas (e.g. multiplayer, save system); the session gets those
      dossiers to read. The planner fills this in. Empty = none.
epic: the id of the epic this ticket belongs to (e.g. E-001); empty = a ticket on its own.
stadium: the number of the stage within the epic (e.g. 2); empty = no stage. A stage ends with a test by the
         owner; tickets of a later stage wait until every earlier stage is approved.
na: tickets that have to be finished first, separated by commas (e.g. T-003, T-004).
soort: code, config, data, docs, tests or gemengd (mixed). omvang: klein, middel or groot (small, medium, large).
       The intake and the planner fill in these two; they say beforehand what kind of task it is.
model: a model other than the profile's for this ticket (e.g. fable); empty = the ladder of the profile. The
       rungs keep their effort. Can also be set on the page of the ticket.
controles: names of existing checks that belong to this ticket, separated by commas. Within a stage the gate then
           runs only those (plus what the ticket adds itself); empty = the gate chooses by the changed files, and
           runs everything it has no rule for. 'geen' (none) = someone looked and no existing check belongs to
           it (then only what the ticket adds or changes runs). If a name is in more than one list of checks,
           write step:name (e.g. world:inspect). The intake and the planner fill this in.
mag_wijzigen: fill in only if this ticket has to change a protected test or check on purpose
              (e.g. tests/checks.json). Leaving it empty is the normal state.
-->

## Doel
<!-- Goal: what has to be different after this ticket, in one or two sentences. -->

## Acceptatie
<!-- Acceptance: requirements that can be run: which test or check has to pass, which behaviour has to be measurable. -->

## Geraakte bestanden
<!-- Files touched: the paths, classes and interfaces it is about, and which existing tests belong to them. -->

## Buiten scope
<!-- Out of scope: what the agent explicitly must not touch. -->

## Open vragen
<!-- Open questions: has to be empty before the ticket is run. The intake puts its questions here. -->
