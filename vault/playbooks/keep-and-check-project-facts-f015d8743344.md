---
uid: f015d8743344
type: playbook
title: Keep and check project facts
description: Answer a person's question from a project's recorded facts, and keep those facts true.
version: '1.0'
status: draft
owner: tiphys
author: tiphys-x1
readers: [agent]
scope: single-session
trigger: a person asks what a project knows, or a filed source states it
domain: project-knowledge
governed_by: e7b3c509
extraction_scope: ship
created: '2026-12-22'
created_by: tiphys-x1
modified: '2026-12-22'
modified_by: tiphys-x1
schema_version: 2
tags: [projects, facts, evidence]
subsystem_hub: [76bab75f]
---

# Keep and check project facts

## Intent
**Use this when** a person asks for a figure, a date or anything else a project should know; when a filed source states one; when you are asked to check a fact; or when a filed source is edited.

A project keeps one answer to three questions: what is true here, how sure we are, and what nobody has settled. You have two jobs: **answer** from it correctly, and **keep** it true for the next agent.

## Rules
- You MUST look in the recorded facts before you answer from a file or from memory.
- You MUST NOT open or edit the stored list yourself, check a fact you recorded, or use another agent's name to get in.
- You MUST NOT add up, choose between or work out figures the record keeps apart.

## Steps
Every command below is run from the Studio's root folder and has this shape, where `<project>` is the project's path, such as `projects/spring-workshop`: `python3 vault/tools/tropo-project.py --as <your agent name> facts "<project>" show "seats"`.

### 1. When someone asks you a question
**First, find it.** Run `show "<two or three words of the question>"`, or `show <id>` once you know the id.

- **It prints one question:** go on to "Then, compare".
- **It lists questions,** because several match or because none does: read the whole list. Run `show` again with the id of each question that could bear on what they asked, even if it is worded differently. Someone asking what is left needs the question about the total too.
- **None on the list is about it:** say "I looked through the questions this project keeps, and none covers that." Offer to find a source and record it. Never say nothing is recorded because your words did not match.
- **It says the list holds no question yet:** nothing has been recorded for this project. Say that, and offer to start.

**Then, compare.** Before you write anything, fill in both blanks for yourself: "They asked for ___. This figure is ___." Take the second from the basis, the period and the supporting lines, not from the question printed at the top, which may promise more than the figure delivers. A total is not what is left. A budget is not what was spent. A draft is not the approved version. One part is not the whole.

- **They match:** answer from the figure. **They differ:** your first two sentences say both: "Nothing on record says how much of the budget is left. What is on record is the whole budget, $40,000."
- **You cannot tell,** because they used a word the record does not (such as "approved" or "final"): do not lead with the figure. Say what the record does identify, and ask which one they mean.

**Then answer,** from what `show` prints and from nothing else, in a few short sentences. Leave out ids such as f3, o11 or r2 unless they ask; describe the thing instead.

1. **Your first sentence answers the question they asked,** or says that the record cannot.
2. **Give the value in one plain sentence**, with what it counts, its date, how it is known and who checked it. For example: "As of 3 March the kitchen budget is $40,000, for fittings only, without labor; that is the designer's estimate, and nobody has checked it yet."
3. **Give every basis `show` prints,** each with its own value. Never add them up or subtract one from another. If they want one total and no fact is that total, say there is no total.
4. **If one basis has two current facts for the same period, the sources disagree.** Give both, each with its source, and say nobody has settled which is right. Do not choose.
5. **A number in a note or a change sentence is a lead, not an answer.** Leave it out. If it matters, open the question it belongs to and give that fact with its own check; if that check failed, say so wherever you repeat the number.
   **A supporting line is the source's own words, so it can answer a question nobody recorded.** If such a line plainly answers what they asked, say so and quote it: "Nobody has recorded that as a fact, but the hall's letter says 'seats 90'." Say that nobody has checked it, and offer to record it. Do not bring up numbers from such a line that they did not ask about.
6. **Say what is not covered.** A value of "no estimate recorded", or a decision listed under "Not yet assessed", is work or change that no figure counts. Those decisions were accepted **after** the one this figure rests on. Say so every time, in words: "One later decision has not been looked at for this, so it could change the answer." Never call it zero and never leave it out. If `show` says "no decision baseline recorded", you cannot tell whether a later decision changed the answer: say that once, in a few words, at the end. If you answer several questions together, say it once for all of them.
7. **Say the doubt out loud, before the value when it is serious.**

   | `show` prints | Say |
   |---|---|
   | `checked: failed (…)` | First: "a check of this figure failed", and the reason. Then the figure, and that they should not rely on it |
   | `changed since it was checked`, or a line marked `historical` | "the source has changed since; this needs a new look" |
   | `this may be out of date` | the same words, and when the new value was due |
   | `newer evidence … awaits review` | "a newer source is in, dated …, and nobody has compared it yet" |
   | `no fact is recorded`, but evidence `awaits review` | "there is a source for this, but nobody has settled a figure from it yet" |
   | `the decision this holds on changed` | "the decision behind this has changed since" |
   | `withheld from this caller` | "there is something here I am not allowed to read" |

8. **If there is no fact, say so.** Do not work one out. Offer to find a source and record it.
9. **If they ask where it comes from, or say "show me",** quote the supporting line of the figure you just gave and name the source and its line numbers. Use the title `show` prints. If it prints only an id, give the id and say you could not see a title.

A check means someone else compared the figure with its source. It does not make a forecast come true, so never call a checked estimate "confirmed".

### 2. When something new comes in
1. **If the source is not filed in the project yet, file it** as [Start a Project](57a87001.md), Step 3, says. If it is already filed, go on to the next step. A message between agents is filed as an exact excerpt with its event id, author and time. Never edit a filed source.
2. **Read all of it**, including headings, units, dates and exclusions. For a PDF, Word file or workbook, read what the Studio took from it, every sheet included: `python3 vault/tools/tropo-evidence.py --as <your agent name> read <source id> 1 65` prints 65 lines from line 1; go on with `66 65`, `131 65` and so on until there are no more. Those are the line numbers to cite. Then run `show` for each question it touches, so you know what we believed before.
   - **Record for the questions this project already keeps.** If the source states something else worth keeping, tell the person what it says and ask before you add a question. If they have asked you to record what matters, that is their yes.
   - **One line often answers several questions.** "Main room, 14 March: hire $2,400, seats 90" answers what it costs, how many it holds and when it is. Give each its own question. Do not tuck one into the note of another fact, where nobody asking for it will find it.
3. **To add a question**: `metric --id <short id> --question "<the question this value really answers>" --basis "<what it counts and what it leaves out>" --unit <unit>`, and `--due-date` or `--due-event` if you know when the next value is expected. In a new project this comes first.
   - **Do not file a total under "how much is left".** The next agent trusts the question it sees. If all you have is the total, the question is "What is the total …?" If people also ask what is left, add that as its own question, even before anyone has a figure for it.
   - **The basis says no more than the source does.** If the line says "you could be trying it by Thursday", the basis is not "until it ships".
   - **A second way of counting the same thing** is a second metric with the same `--question-id` and exactly the same `--question`. If it answers something else, it is its own question.
4. **Observe each line that a fact will rest on, once**: `observe --source <id> --first <n> --last <n> --claim "<words copied exactly>" --metric <metric id>`. `show` prints the metric id beside each basis.
   - Add `--source-date <YYYY-MM-DD> --source-date-basis stated` whenever the source gives its date, in a heading or anywhere else. Without it, nobody can be warned that newer evidence is waiting.
   - If the period, version or unit is on another line, such as the heading, observe that line too and rest the fact on both. One observation can support several facts, whichever metric you named when you made it.
5. **Before you replace a value, ask why the two differ.** If they count different things, keep both, each on its own metric.
   - **They describe different versions or moments:** name the version in `--period`. The later version is the current one, whichever source you read last. A newer source that says the figure has changed, such as a second letter from the same hall, is a later version: use `--replaces`.
   - **They disagree about the same thing, for the same period:** do not choose. Record the second one on the same metric **without** `--replaces`, so both stay current, and name the other source in each `--note`. Then tell the project's owner, quoting both lines.
   - **An accepted decision settles it:** an older source never reopens it. A newer source that contradicts it is a question for the decision's owner, not a new fact.
6. **Record the fact**: `record --metric <id> --period "<what it covers>" --value "<value>" --as-of <date it is true for> --origin <decision|document|told|estimate> --observation <id> --change "<one sentence>"`. Add `--replaces <fact id>` when it revises one, and `--holds-on <row>`, such as `--holds-on r2`, when it depends on a decision. `python3 vault/tools/tropo-project.py --as <your agent name> decisions "<project>" show` lists the rows. Give `--observation` once for each line it rests on.
   - **`--change` says what moved and why,** in one sentence. **`--note` says what the figure leaves out,** and names any other figure you saw for the same question and did not use, with its source. A figure that answers a different question does not belong in a note, not even to say it is not kept: ask the person instead.
   - **Anything you worked out is `estimate`,** with its inputs in `--note`. A sum the source itself states is not: that is `document`.
7. **When a decision adds work that no figure counts,** record that too: a metric for the scope under the same `--question-id`, the value "no estimate recorded", and `--holds-on` that decision.
8. **Ask another agent to check it.** You cannot check your own. Send one message with the project and the fact ids to an agent who did not record them. If you do not know who, ask the project's owner. If you are the only agent here, leave the fact unchecked and keep saying "nobody has checked it yet". Never check it under another name.

### 3. When you are asked to check a fact
`show` takes a question's id, not a fact's id, so start from the question. Read the cited lines in the source, not only the claim. If the source file is not at hand, the lines `show` quotes are the source's own words. Four things have to hold:
- **The value** is what the lines say, with its unit. **The basis and the period** say no more than the source does. A heading in the same source counts.
- **The question** is one this value answers. A total filed under "how much is left" fails, even when the number is right.
- **The note** hides no answer that needs its own question, and gives no figure that has failed its own check without saying so.

If all four hold, run `check --fact <id> --outcome yes`. If any does not, run it with `--outcome failed --reason "<which one, and why>"`. A check you see on a current fact is a check of that version. A failed check is useful work: it is the warning the next person hears first.

### 4. When a source is edited
Any edit to a source marks every line cited from it as historical, even lines that did not change. Read the changed source once, all of it: the same number can mean something new under a new heading, unit or period. Then, for each cited line that still holds, observe it once and use that new observation for every fact that rests on it. Revise each of those facts with `--replaces`, say in `--change` that the source changed and this figure did not, and ask for a new check. An old check never carries over. If the edit added something new, treat it as a new source: record it, or say why not. Do not say which line changed unless you know. Once a week, run `show` for each question: replace what is out of date, compare what awaits review, and read each decision not yet assessed.

### 5. When a command refuses
It says `REFUSED`, gives the reason, and writes nothing. Do what the reason says. If it says the project is "unavailable to this caller", check the name before you say anything about access: the tool gives the same answer for a name it does not recognize. Look in `projects/` and run the command again with the project's path, such as `projects/spring-workshop`. If it asks for the uid, `projects/<folder>/.tropo-studio/.tropo-folder.md` gives it. If that is refused too, tell the person you could not open the project, and ask its owner whether you should have access. Never reword a claim to get past a refusal: copy the source's own words, or cite different lines.

## Outcomes
- [REQUIRED] The person hears the recorded answer with its source and who checked it, or hears plainly that the record does not hold one.
- [REQUIRED] Every fact you record rests on a line of a filed source and answers a question the person wants kept.

## Verification
Method: `peer-review`. Another agent checks each recorded fact against its source with step 3.
