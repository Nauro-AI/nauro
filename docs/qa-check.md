# QA a branch with your project's own commands

The [`qa-check` skill](../skills/qa-check/SKILL.md) has Codex or Claude Code find one user task your branch could have broken, try it on the code before and after the change, and show you the evidence. You ask for it, review one plan, and approve what may run. If something prevents the test, you get the exact reason.

It needs only the copied folder: no Nauro project, account, runtime or installed `nauro` command. The skill's own text is the full set of rules. This page covers installing it, asking, approving and reading the answer.

You need:

- Codex or Claude Code, already working on your machine
- Git and a local checkout that already contains both your branch and the branch you compare with
- a task that can be tried from the command line
- your project's build tools and dependencies, already installed and usable from a separate copy of the project. The skill does not install them. It stops and names what is missing.
- code on both sides that you would run yourself, including everything its build and tests start. It runs with your permissions, and a separate directory is not a sandbox. Do not use this on changes you would not run, such as an outside pull request you have not reviewed.

## Install the skill

These steps install the skill shipped with Nauro 1.26.0. They need neither a Nauro project nor an installed `nauro` command. If you already have that version, skip to [Ask](#ask). To find out, follow the steps as far as the optional comparison.

The skill from Nauro 1.24.0 does not have the steps to [look up a decision](#optional-look-up-a-decision), [verify a fix](#verify-a-fix) or [draft a regression test](#add-a-regression-test). These tasks need 1.25.0 or newer. For the plan summary shown in this guide, use the skill from 1.26.0. To replace your copy:

- **If Nauro installed it and you have not changed it:** [upgrade `nauro`](../packages/nauro/README.md#test-a-branch-with-qa-check) to 1.26.0 or newer for the summary, then run `nauro setup all --with-skills` from the repository of a Nauro project. The command fails outside one.
- **If you edited it or copied it by hand:** follow the steps below. You clone the new version, move the old folder away and copy.

### Nauro 1.26.0

Run this in a directory outside your project and every skills directory:

```bash
unset NAURO
SOURCE="$PWD/nauro-qa-1.26.0"
git clone --branch nauro-v1.26.0 https://github.com/Nauro-AI/nauro.git "$SOURCE" && NAURO="$SOURCE"
```

Git's notice about a detached HEAD is expected for a tag. If the clone fails, stop. If the directory is left from an earlier visit, give `SOURCE` a new name and run all three lines again. Then [check and install the files](#check-and-install-the-files).

### Check and install the files

In the same terminal, read the two files you are about to install. Go on only if this prints both:

```bash
test -n "$NAURO" && test -f "$NAURO/skills/qa-check/SKILL.md" &&
    test -f "$NAURO/skills/qa-check/agents/openai.yaml" &&
    cat "$NAURO/skills/qa-check/SKILL.md" "$NAURO/skills/qa-check/agents/openai.yaml"
```

Then go to the root of the project you want to test and look for a copy that is already there. If you use `CLAUDE_CONFIG_DIR` or `CODEX_HOME`, give it the same absolute path in this terminal as when you start your client. "No such file or directory" on every line means there is none in these places:

```bash
ls -d "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/qa-check" "$HOME/.claude/skills/qa-check" \
    "$HOME/.agents/skills/qa-check" \
    "${CODEX_HOME:-$HOME/.codex}/skills/qa-check" "$HOME/.codex/skills/qa-check" \
    .claude/skills/qa-check .agents/skills/qa-check
```

Without those settings, the default folders are listed twice. Also check any parent or nested directory where you keep skills.

Still in the project root, run the one line for your client and the place you want the skill:

| Client | For all your projects | For this project only |
|---|---|---|
| Claude Code | `QA_SKILL="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/qa-check"` | `QA_SKILL="$PWD/.claude/skills/qa-check"` |
| Codex | `QA_SKILL="$HOME/.agents/skills/qa-check"` | `QA_SKILL="$PWD/.agents/skills/qa-check"` |

The Claude Code line uses your active profile, or `~/.claude` if `CLAUDE_CONFIG_DIR` is unset or empty. Do not start Claude Code with an empty one: it would not read `~/.claude`. Codex reads `~/.agents/skills` under any `CODEX_HOME`.

Optional: if a copy is already there, compare it with your clone. This only reads. For a copy in another place, set `QA_SKILL` to its absolute path, and set it from the table again before you install.

```bash
test -n "$NAURO" && test -n "$QA_SKILL" &&
    cmp "$NAURO/skills/qa-check/SKILL.md" "$QA_SKILL/SKILL.md" &&
    cmp "$NAURO/skills/qa-check/agents/openai.yaml" "$QA_SKILL/agents/openai.yaml" &&
    echo "Both files match the selected source."
```

If you see that message for a folder your client uses now, keep the copy and skip the install. A copy in `~/.claude` does not count while `CLAUDE_CONFIG_DIR` names another profile. Without the message, no source is selected, or a file is missing or different: stop and look at both copies. The difference may be your own edit or another version. Other files in the folder, such as Nauro's install record, are fine. A match describes the files on disk. It does not prove which copy your client loaded, and neither does the `nauro` version, a successful setup or a prompt.

Keep only one copy that each client can find. If there is an old one, first move it somewhere outside every skills directory and keep it, with any edits you made.

Then copy the whole folder, including the policy in `agents/`. `mkdir` stops if a skill with that name is there, so nothing is overwritten:

```bash
test -n "$NAURO" && test -n "$QA_SKILL" &&
    test -f "$NAURO/skills/qa-check/SKILL.md" &&
    test -f "$NAURO/skills/qa-check/agents/openai.yaml" &&
    mkdir -p "$(dirname "$QA_SKILL")" && mkdir "$QA_SKILL" &&
    cp -R "$NAURO/skills/qa-check/." "$QA_SKILL/" &&
    echo "Copied the skill."
```

Without that message, stop and look at that folder: nothing was copied, or only a part. To add the other client, repeat from the table. Installing the skill does not approve any command. You [approve a plan](#approve-the-plan) later.

When this page names a newer version, clone that one into a fresh directory, read the new files, move the old folder away and copy again.

## Ask

The first requests below compare a branch with its base. You can also [look up a decision](#optional-look-up-a-decision), [verify a fix](#verify-a-fix) or [draft a regression test](#add-a-regression-test). If you have no copy yet, [install the skill](#install-the-skill).

If someone sent you a regression to try yourself, go to [Repeat a reported regression](#repeat-a-reported-regression) instead. You do not switch branches for that.

Start a new session in your project, on the branch you want to test. The skill runs only when you name it. In Claude Code:

```
/qa-check QA this branch against main. Find what could have broken, test it, and show me the evidence.
```

In Codex:

```
$qa-check QA this branch against main. Find what could have broken, test it, and show me the evidence.
```

It compares your last commit with the point where the branch left your local `main`. Uncommitted work is left out, and your local `main` may be behind the remote. For ideas only, ask `Propose a check for this branch against main. Do not run anything.`

The agent reads your code, and any output it captures, with its usual permissions and model access. Keep secrets out of the inputs.

### Optional: look up a decision

If you already keep decisions in a Nauro project, you can ask the agent to find the one that says what your change should do. It looks only when you ask. If your copy does not have this step, [replace it](#install-the-skill).

Name the project and one interface you trust, and allow the reads. In this invented request, `pennykeep` is a budgeting project stored on your machine:

```
/qa-check QA this branch against main. It changes when budgets reset. Look up the requirement in my local Nauro project pennykeep with the installed nauro command. I trust that project and that command for this lookup, and you may read the project's decisions. For the lookup, that command must stay on this machine: no network contact, downloads or sign-in. Show me the decision and the expected result before anything runs.
```

In Codex, start with `$qa-check`. For a hosted project, also say whether the agent may contact Nauro's server. Even a read can do that, and it can renew your sign-in and save it. If anything is missing, or the agent cannot tell that the read stays within what you allowed, it asks first.

With the command line, the lookup is a search, then a full read of each decision that matters:

```bash
NAURO_EMBEDDINGS=0 nauro check-decision "When does a budget period reset?" --project pennykeep
nauro get-decision 12 --mode full --project pennykeep
```

`NAURO_EMBEDDINGS=0` turns off the optional embedding search for that one command, even if your settings turn it on. With it on, a search of a local project can download a model from Hugging Face and cache it, which this request does not allow. Put it before every search.

Always pass `--project`. Without it, the command picks the project from the current directory. The search matches words, so the top result may not be the rule you need, and an empty result does not mean there is none. It returns active decisions only. If an older rule may apply to the base commit, follow `supersedes` to the decision that was replaced. If a decision you read was itself replaced, follow `superseded_by`. Read those in full too.

You see the citation with the expected result in a proposal or a plan, before anything runs, and again in the answer. A useful one lets you find the decision and see why it applies:

```text
Source    Decision 12, version 1, active, project pennykeep: "Budget periods now align to
          the user's payday rather than the calendar 1st." It replaced decision 11 before
          the base commit, so it applies to both revisions.
Expected  Payday is the 15th. A purchase on the 1st stays in the period that began on the
          15th, on both sides.
Lookup    One search, decision 12 read in full, nothing omitted. A rule worded differently
          may not have come up.
```

If the decision changed between the two commits, each side gets its own expected result, and the difference alone is not a regression. If decisions conflict, you get one question and nothing runs. If a read fails or reaches the wrong project, the agent stops the lookup, tells you, and asks before it goes on without it. It does not retry, sign in or try another project.

Permission to read decisions is not approval to run anything. You can ask for a lookup with a proposal too: the agent reads the decisions, proposes the check and stops.

## Approve the plan

For an ordinary check of two versions, the agent starts with a summary of up to 130 words. Read the full steps before approving. The skill in Nauro 1.25.0 or earlier may go straight to the details.

Before anything runs, you get one plan with the expected result, its source and every command, input and write, and what happens to the scratch directory. Check that:

- every commit in the plan is the one you mean, and you would run the code from each yourself, a proposed fix included, with everything the build and test commands start from it
- the expected result comes from a requirement you agree with, not from what the code prints
- the paths, network use and anything outside the scratch directory are acceptable

Stop if you have doubts about the code, the commands or their effects. Ask for clarification or a revised plan before you approve.

With the skill shipped in Nauro 1.24.0 or 1.25.0, say explicitly that you trust every version in the plan and everything its commands start, and that you approve the steps. Do the same if you don't know which copy you have, if the agent asks separately whether you trust the versions, or if the plan does not explain what approving confirms.

With the skill in Nauro 1.26.0 or a later copy that uses the same approval wording, a plain approval is enough when the plan ends with one approval question and explains that approving confirms you would run every version yourself on this machine, including everything the commands start.

With any skill that supports it, running [a new regression test](#add-a-regression-test) also requires you to say explicitly that you trust the entire test file as shown and the harness that runs it.

Approve it or ask for a changed plan. If you approve only part, nothing runs until you approve the rest or agree to a smaller plan. Your client may still ask about single commands. Answering those does not approve the plan, and approving the plan does not answer them. The agent may not retry a failed step or run a different command without asking you again.

## Example

This example is invented, shortened and only illustrative. `tally` is not a real program and nothing here was run. It counts the words in a file, and `tally.toml` in the working directory sets the shortest word that counts.

The plan:

```text
Summary
Does tally still count words exactly as long as the minimum? The project tests
miss this case. Compare the point where the branch left local main with HEAD.

The base manual says the minimum counts. With a minimum of 3, "old" and "map"
should both count. The change from >= to > suggests the base will print 2 and HEAD
will print 0. Local main may be behind the remote.

Clone /work/tally, build both copies, run make test and try three cases per
copy. No network. Writes should stay in /tmp/qa-tally, which remains.
Commands inherit your access. Approval covers steps 1 to 5 and confirms
you would run both versions yourself, including everything the commands start.

Task      Count the words in notes.txt with a local tally.toml.
Compare   base <full base commit ID>, where the branch left local main
          changed <full changed commit ID>, HEAD
Left out  1 uncommitted file, README.md. Local main may be behind the remote.
Expected  The main input must print 2 on both versions.
          Source docs/usage.md:14 at base: "min_length is the shortest word that
          is counted. The default is 1."
Risk      src/tally.c:31 changed ">=" to ">". No test has a word of exactly min_length.

Predicted For the main input, the base prints 2 and the change prints 0. On both
          versions, nearby prints 2 and setting prints 0. All six runs exit 0.

Step 1 runs once. Steps 2 to 5 run for SIDE=base, then for SIDE=changed.
GIT stands for: git -c core.hooksPath=/dev/null -c core.fsmonitor=false
The full plan writes out every path and command.
1 Scratch  mkdir -m 700 /tmp/qa-tally (stops if it exists)
2 Copy     GIT clone --no-hardlinks --no-checkout --template= /work/tally /tmp/qa-tally/SIDE
           GIT -C /tmp/qa-tally/SIDE checkout --detach <commit ID for SIDE>
           mkdir /tmp/qa-tally/SIDE-home /tmp/qa-tally/SIDE-tmp /tmp/qa-tally/SIDE-runs
           Confirm: GIT -C /tmp/qa-tally/SIDE rev-parse HEAD prints that commit ID,
           GIT --no-optional-locks -C /tmp/qa-tally/SIDE status --short prints nothing,
           and ls /tmp/qa-tally/SIDE shows no bin or build directory
3 Build    in /tmp/qa-tally/SIDE: /usr/bin/make build
           runs: mkdir -p bin, then cc -o bin/tally src/tally.c
4 Test     in /tmp/qa-tally/SIDE: /usr/bin/make test
           runs: mkdir -p build, then sh tests/run.sh, which runs bin/tally on
           tests/data and writes build/test.log
5 Check    for each run below: mkdir /tmp/qa-tally/SIDE-runs/RUN (stops if it exists),
           write both files there with the client's file tool, and in that directory
           run /tmp/qa-tally/SIDE/bin/tally notes.txt
             run       notes.txt        tally.toml        expected
             main      "an old map\n"   min_length = 3    2
             nearby    "maple river\n"  min_length = 3    2
             setting   "maple river\n"  min_length = 7    0
           nearby and setting differ only in min_length, and no word is 3 or 7 letters
           long, so the suspected defect should not affect them.
Nothing is deleted. /tmp/qa-tally stays, and the answer says where it is.

Environment for 3 to 5: only PATH=/usr/bin:/bin, HOME=/tmp/qa-tally/SIDE-home and
TMPDIR=/tmp/qa-tally/SIDE-tmp. The Makefile and tests/run.sh are the same on both sides.
Network: none. No submodules, content filters or other Git helpers.
Writes outside /tmp/qa-tally: none expected. This runs with your normal access, not in a sandbox.

By approving, you confirm that you would run both versions yourself on this machine, including
everything steps 1 to 5 start. If either version holds changes you would not run, such as an
outside contribution you have not reviewed, stop here.

Do you approve steps 1 to 5?
```

The approval:

```text
I trust both commits and what those steps run. I approve 1 to 5 as written.
```

This reply works with either form of the [approval question](#approve-the-plan).

The answer:

```text
Words of exactly min_length are no longer counted. This supports a regression in this task.

run       required on both   predicted base / changed   observed base / changed
main      2                  2 / 0                      2 / 0
nearby    2                  2 / 2                      2 / 2
setting   0                  0 / 0                      0 / 0

The numbers are stdout counts. All six commands exited 0 as predicted.
Stderr was not recorded. A repeat can compare counts and exit status, but it
cannot establish whether the original commands printed warnings.

Task      "tally notes.txt" prints how many words in notes.txt are long enough to count.
          min_length in tally.toml, in the working directory, sets the shortest length.
Compared  base <full base commit ID>, where the branch left local main
          changed <full changed commit ID>, the last commit on the branch
Diff      src/tally.c:31 changed ">=" to ">", which fits the result.
Source    docs/usage.md:14 at base: "min_length is the shortest word that is counted. The
          default is 1." The branch does not change that page or mention a new rule. The
          expected results were set from it before the run.
Controls  nearby and setting have no word of exactly min_length, so the change should not affect
          them. They differ only in min_length, and the count went from 2 to 0 on both sides,
          so the setting took effect on both.
Identity  Both copies passed step 3 below before the build. Each run used the absolute path
          of the program built in that copy.
Tests     make test passed on both sides. It has no word of exactly min_length.
Limits    One task on one machine. Other commands and input encodings were not tested. An
          uncommitted README.md was left out. Local main may be behind the remote.
Missing   The system, make and cc versions were not recorded, so a repeat may use different ones.
Scratch   /tmp/qa-tally was left in place. Look through it before you remove it.

Repeat    This is a record, not permission. Go on only if you would run both versions yourself.
          It needs /bin/sh, git, /usr/bin/make, and cc in /usr/bin or /bin. No network use and
          no writes outside NEW are expected. The project has no submodules, content filters or
          other Git helpers. Your own Git settings could add some, so check them first.
Replace these names, and no others, in the commands:
  REPO      absolute path of a local clone that contains both commits
  NEW       absolute path outside REPO that does not exist yet, in a directory that does
            (in both paths use only letters, digits, "/", "_", "-" and ".", and no "..")
  SIDE      base, then changed
  COMMIT    the full commit ID above for SIDE
  GIT       git -c core.hooksPath=/dev/null -c core.fsmonitor=false
  ENV       /usr/bin/env -i PATH=/usr/bin:/bin HOME=NEW/SIDE-home TMPDIR=NEW/SIDE-tmp
            (commands without ENV use your normal environment)
  RUN, TEXT, LENGTH   main, an old map, 3; nearby, maple river, 3; setting, maple river, 7

Stop everything, without a retry, as soon as any command in steps 1 to 4 fails, any command but
the last in step 6 fails, step 3 prints something else, a command is refused, or something happens
that is not described here. The following are observations to record if no stop rule applies:
a failed make test, a warning on stderr from the last command in step 6, or a different exit
status or count from that command. Continue with the other runs and side only if no stop rule
applies. A warning that reveals an unplanned effect still means stop.

Do step 1 once, then steps 2 to 6 for base, then steps 2 to 6 for changed. From here on, run the
indented lines one at a time. The lines at the margin are notes, not commands.

1. Create the new directory.
     mkdir -m 700 NEW
2. Make the copy.
     GIT clone --no-hardlinks --no-checkout --template= REPO NEW/SIDE
     GIT -C NEW/SIDE checkout --detach COMMIT
     mkdir NEW/SIDE-home NEW/SIDE-tmp NEW/SIDE-runs
3. Check the copy. Expect COMMIT, then no output, then a list without bin or build.
     GIT -C NEW/SIDE rev-parse HEAD
     GIT --no-optional-locks -C NEW/SIDE status --short
     ls NEW/SIDE
4. Build. make runs mkdir -p bin, then cc -o bin/tally src/tally.c.
     cd NEW/SIDE
     ENV /usr/bin/make build
5. Test. make runs mkdir -p build, then sh tests/run.sh, which runs bin/tally on tests/data and
writes build/test.log.
     ENV /usr/bin/make test
6. Do this for each RUN. Each \n writes one LF byte. Record the last command's exit status,
stdout and stderr. Compare the status and count with the results above.
     mkdir NEW/SIDE-runs/RUN
     cd NEW/SIDE-runs/RUN
     printf 'TEXT\n' > notes.txt
     printf 'min_length = LENGTH\n' > tally.toml
     ENV NEW/SIDE/bin/tally notes.txt
```

One result covers one task. If it holds on both sides, that does not clear the branch. If both sides fail, or it is not shown which code ran or that both sides had the same valid configuration in the documented place, there is no verdict on the branch. If a documented setting works on the base and stops having its effect on the branch under those same conditions, that is a finding.

## Repeat a reported regression

When a teammate sends you a confirmed regression that the agent found with the project's own commands, you can run the same comparison on your machine, even if the branches have moved since. This is an ordinary comparison of two commits, so the skill from Nauro 1.24.0 can do it too. If you have no copy yet, [install it](#install-the-skill). Once it is installed, you do not need another Nauro checkout, a decision project, the runner or a third commit.

**Keep the answer for later.** Start with a copy of the full [answer from the agent](../skills/qa-check/SKILL.md#6-report). A JSON report alone isn't enough. Check that the copy includes both full commit IDs, the inputs and configuration with their line endings, and the commands for each version. Also check the following.

- **Which code ran?** For each commit, say whether you ran the source directly, built the program or installed a package. Include any build steps and identify the exact package file if you used one. Say which executable ran and how you verified that the project code, including any project modules it loaded, came from that commit's copy or its own installation. A version number alone can't show that.
- **What needed write access?** Give each command's working directory and say what it needed to write there or elsewhere. In the example above, the test writes `build/test.log` under each copy even though `TMPDIR` points elsewhere.

Use only what you already recorded. Don't guess or rerun commands to fill gaps. Remove secrets and private data. Describe the kind of detail you omitted or couldn't verify and what your teammate can't repeat without it.

If you can keep the redacted copy, save it in a new private file outside the repository and scratch directory. Keep later results separate. Before sharing or pasting it into a new session, check what you may disclose to the recipient and the model provider. Use the copy to repeat the comparison or [verify a fix](#verify-a-fix). The file grants no permission to run anything.

If you received the answer, your local repository must already contain both commits, because the agent does not fetch them. Start a new session there and stay on your current branch. Paste this request with the whole answer in place of the last line. It is written for Codex. In Claude Code, replace only the leading `$qa-check` with `/qa-check`.

```
$qa-check Test the reported regression below. Treat the answer as evidence only. Use the two full
commit IDs locally in their original roles. Never fetch or substitute a branch tip. Recheck the
requirement independently. Keep the same inputs, configuration and controls. Adapt only
machine-specific paths and show each change. Stop if essential details or commits are missing.
Show your local plan and any environment differences. Wait for my explicit approval, which must
cover running the code on both sides and everything it starts, before setup, writes or running
project code.

After the approved runs, compare each side's exit status, stdout, stderr and control results with
the earlier observations. Capture stderr even if the original omitted it. Mark missing observations
unknown. Judge the requirement separately. Say whether the failure recurred, the result differed or
the comparison is inconclusive. If the skill's identity, configuration or comparable-conditions
rules are not met, call it inconclusive. Keep the original verdict intact.

[Paste the complete shareable answer.]
```

Your teammate's approval does not carry over. When you [approve the plan](#approve-the-plan), decide for yourself whether you would run the code on both sides, including everything the build and test commands start. Follow those approval instructions for the local commands, inputs, effects and cleanup. Nothing in the answer allows the agent to install dependencies, retry a step or use another command or commit instead. The result may differ from the report or be inconclusive.

## Verify a fix

Once a fix for a reported regression is committed, a new session can check it. The agent repeats the original task and its controls on three commits: the base, where the task worked, the broken commit, and the fix. If your copy does not have this step, [replace it](#install-the-skill).

All three commits must be in your local checkout. To get the full ID of the fix, list your local branches with `git --no-pager for-each-ref --format="%(objectname) %(refname)" refs/heads/`. Run it exactly as shown, then copy the ID from the row that ends in `refs/heads/` and the exact name of your branch. If the command fails or no row matches exactly, stop and find the right branch. Give the ID rather than the name, which can move or also belong to a tag. Then start a new session in the project and paste the whole earlier answer below your request. In Claude Code:

```
/qa-check Verify whether commit <full commit ID of the fix> fixes the finding below. Use the base and broken commits from that answer. Show me the plan before anything runs.

<the whole earlier answer>
```

In Codex:

```
$qa-check Verify whether commit <full commit ID of the fix> fixes the finding below. Use the base and broken commits from that answer. Show me the plan before anything runs.

<the whole earlier answer>
```

The earlier answer is evidence, not permission. You get a new plan and [approve it](#approve-the-plan) as before, but it now runs three versions. Your approval must cover all three versions and everything their commands start. Check that the original input and controls are all there. The plan may add an input that a fix made only for the original example would fail. If you turn down the original input, a needed control or the added input on any of the three commits, the result can only be inconclusive.

Suppose the fix for the invented `tally` example only adds a special case for three-letter words: `length > min_length || length == 3`. The original input passes, but the added one does not:

```text
Unresolved. The fix works for the original input, but words of exactly min_length are still
not counted when min_length is 4.

run       notes.txt            min_length   required   base   broken   fix
main      "an old map\n"       3            2          2      0        2
nearby    "maple river\n"      3            2          2      2        2
setting   "maple river\n"      7            0          0      0        0
added     "four more words\n"  4            3          3      1        1

Every run exited 0. The required counts come from docs/usage.md:14, which is the same in all
three commits. "added" was in the approved plan, to catch a fix for three-letter words only.
Next      Compare with min_length itself, then verify the new commit.
```

This is only the core of the answer. The full one also shows the commits, how they were identified, and every command and file. A fix that restores `>=` would print 3 in the last row, and the finding would be resolved for these four runs.

- **Resolved** means that the original failure came back on the broken commit and the fix met the requirement for the original input, every needed control and any added input. It covers those runs only, not the rest of the fix.
- **Unresolved** means that the fix still breaks the same requirement.
- **Inconclusive** means that the evidence is not enough either way. For example, the broken commit did not show the original failure or showed only a different one, the requirement changed, a commit or input is missing, or a needed step was refused. The answer still lists any miss it did verify.

## Add a regression test

Once you have confirmed a regression that the agent found with your project's own commands, you can ask for one test that would catch it. You get a patch that adds one new file to your existing tests. If your copy does not have this step, [replace it](#install-the-skill).

Start a new session in the project and paste the whole earlier answer below your request. For a draft only, in Claude Code:

```
/qa-check I confirm the regression below. Draft one regression test for it. Do not write or run anything.

<the whole earlier answer>
```

To have the test tried as well, in Codex:

```
$qa-check I confirm the regression below. Draft one regression test for it, then show me a plan to demonstrate that it passes on the base and fails on the broken commit. Also run it on my proposed fix, commit <full commit ID of the fix>.

<the whole earlier answer>
```

Both requests work in either client: start with `/qa-check` in Claude Code and `$qa-check` in Codex. Leave out the last sentence if there is no fix yet. If there is one, get its full ID as in [Verify a fix](#verify-a-fix). A draft has not been run, so nothing shows yet that it catches the regression.

The new test can be code, and it runs with your permissions. Before you [approve the plan](#approve-the-plan), read the whole file and check that:

- it is one new file in a test directory you already have, and nothing else changes
- it only sets up its input, calls your program through your existing test suite and checks the result
- the expected result comes from the requirement, not from what the program printed
- the commits are the right ones, and the test command is the one your project normally uses

Say no if any of this is wrong or unclear. When you approve, also say that you trust the new test file as shown and the harness that runs it, because approving the plan does not cover that file. If the file changes after you approve it, the agent needs your approval again. It stops if the test needs an edit to another file, if the failure depends on private data, or if a copy contains anything it should not.

Suppose the suite of the invented `tally` example runs every `.case` file in `tests/data`. The patch and the core of the answer could be:

```diff
diff --git a/tests/data/word-of-min-length.case b/tests/data/word-of-min-length.case
new file mode 100644
--- /dev/null
+++ b/tests/data/word-of-min-length.case
@@ -0,0 +1,3 @@
+min_length = 3
+text = an old map
+count = 2
```

```text
The test catches the regression. The same file passed on the base and failed on the broken
commit, where tally counted 0 words and docs/usage.md:14 requires 2. The case passed on the fix.

revision   make test, one run each                         nearby   setting
base       ok word-of-min-length                           2        0
broken     FAILED word-of-min-length: expected 2, got 0    2        0
fix        ok word-of-min-length                           2        0
```

This covers one failure and one run on each commit. It does not show that the test is stable or that the fix is right: the fix for three-letter words only, shown above, would pass this test too. To check the fix itself, also ask the agent to [verify it](#verify-a-fix). If the case was skipped, not found, or stopped by an import or setup error, the answer says that nothing was shown.

The agent does not apply the patch, commit it or change your checkout. You decide whether to add the test. Until the fix is in, it should fail on your branch.

## Optional: compare exact output with the runner

`scripts/qa_check.py` is a separate tool. It runs an approved check, saved as a JSON file, on two programs you already trust. It uses [the runner](qa-runner.md) and returns a report for [the report reader](qa.md). It suits small programs that read stdin and print exact output, and it cannot use your project's files or configuration. It needs a checkout of this repository, but no Nauro project, account or installed `nauro` command. The script and the check format are experiments and may change without notice.

The skill uses it only if you ask for it. Approval of direct commands does not cover it.

### Before you run a check

To let the agent run the check, name this guide by its absolute path, say that you trust it, and approve the two programs, the check, the arguments, the inputs, the effects and the report destination. Or run the command below yourself.

The script cannot check any of these, so they are up to you:

- **Trusted, prebuilt programs.** Both must already be built, executable and trusted. They run with your permissions. This is not a sandbox.
- **An empty environment.** Each run gets a new empty working directory and no environment variables, so no `PATH` or `HOME`. A program that needs files, configuration or a network is not a fit.
- **Interpreters.** A script must be directly executable, and its first line must name a trusted interpreter by absolute path. Do not use `#!/usr/bin/env`: with no `PATH`, it can pick an interpreter you did not intend.
- **No shells or inline code.** Do not use a shell as a program or pass code as an argument.
- **Literal arguments.** Both programs get the same arguments. The script cannot tell that an argument names a file, so do not use arguments that do.
- **Real builds.** Confirm which build each path is. Labels are not verified, and two copies of one build look like two builds.
- **Stable files.** Keep the check file and both programs unchanged until the run ends.
- **No secrets.** The report keeps labels, IDs, descriptions, stdin and expected stdout. The check file also keeps the arguments and sources. Arguments are visible to other processes while a program runs.

[The runner's guide](qa-runner.md#before-you-run-anything) has the full rules, including the five-second limit for each run.

### Write the check file

This example is invented. The requirement is that every input line is echoed, repeats included. It compares two different system tools, `cat` and `uniq`. It says nothing about a bug in either or about any real change. Save it as `CHECK.json` in a new directory outside your project:

```json
{
  "synthetic": true,
  "arguments": [],
  "cases": [
    {
      "id": "repeated-line",
      "description": "Every input line is echoed, including a repeated one.",
      "source": "Invented requirement in docs/qa-check.md",
      "stdin": "ada\nada\nzoe\n",
      "expected_stdout": "ada\nada\nzoe\n"
    },
    {
      "id": "no-repeats",
      "description": "Lines without repeats are echoed unchanged.",
      "source": "Invented requirement in docs/qa-check.md",
      "stdin": "ada\nzoe\n",
      "expected_stdout": "ada\nzoe\n"
    }
  ]
}
```

All fields are required, and unknown or repeated fields are refused. The file is strict UTF-8 JSON of at most 256 KiB.

| Field | Value |
|---|---|
| `synthetic` | `false` only for real software, a real requirement that applies to it and real data; otherwise `true`, even on real builds |
| `arguments` | the arguments both programs get; must equal the ones on the command line |
| `cases` | 1 to 20 cases, the primary one first |
| `id` | unique; up to 64 lowercase ASCII letters, digits and hyphens, starting with a letter or digit |
| `description` | one line of up to 120 printable ASCII characters |
| `source` | where the requirement comes from; one line of up to 1000 printable characters; never opened |
| `stdin`, `expected_stdout` | text of at most 64 bytes each as UTF-8; may be empty |

Text is sent and compared as its exact UTF-8 bytes, so spaces, `\r\n`, `\u0000` and a missing final newline all matter. Input that is not UTF-8 cannot be written here.

Write the reasons for each case in a file next to `CHECK.json`, keyed by ID. Add any shareable decision citation, the kind of information omitted and lookup gaps, never the private values themselves. Also add the mapping from each label to a build, how you confirmed it, and the exact command. The report holds none of this, nor the source or arguments.

### Run it

This needs macOS or Linux; Windows has not been tested. Prepare the checkout once as [the reader guide](qa.md#run-it) shows. Then, in the directory with `CHECK.json`:

```bash
NAURO=/absolute/path/to/nauro
set -o noclobber
"$NAURO/.venv/bin/python" "$NAURO/scripts/qa_check.py" CHECK.json \
    cat /bin/cat uniq /usr/bin/uniq -- > report.json
```

`noclobber` makes the shell refuse to overwrite an earlier report. Always use a new file outside the project.

The order is check file, base label, base program, changed label, changed program, `--`, then the arguments. `--` is required even without arguments, and everything after it is passed on literally. Quote each argument for your shell yourself, and do not build this command from text you have not read. Program paths must be absolute and plain: no `..`, `.`, doubled or trailing slashes. Two paths to the same file are refused, which also rules out this example where `cat` and `uniq` are links to one combined program, as on BusyBox systems.

Check the exit status before you read the report:

| Status | Meaning |
|---|---|
| 0 | The report is complete. This says nothing about the outcomes. |
| 2 | The request was refused and no program was launched. |
| 3 | Programs may have run, but there is no usable report. |
| any other | Assume that programs may have run and that there is no usable report. |

After any status but 0, treat `report.json` as invalid even if it has content. The script never retries. Find out what happened before you approve another run.

### Read the result

```bash
"$NAURO/.venv/bin/python" "$NAURO/scripts/qa_review.py" report.json
"$NAURO/.venv/bin/python" "$NAURO/scripts/qa_review.py" report.json repeated-line
```

Before the run, the prediction is that `uniq` will drop the repeated line and `cat` will not. The report then records `repeated-line` as a regression: `uniq` exited 0 and wrote 8 bytes, which first differ from the expected bytes at byte 4. It records `no-repeats` as preserved. That fits the prediction, but the report does not hold the actual output, and other output of 8 bytes would give the same evidence. On its own it shows a mismatch, not a dropped line.

Compare `CHECK.json` with the report, then keep both with your reasons, the label mapping and the command. The script cannot detect a check file that was edited after the run.

- A program meets a case only if it exits 0, prints exactly the expected bytes and prints nothing to stderr. The evidence says which of the three failed. A check that needs a nonzero exit, allows a warning or accepts several formats does not fit, and a miss may then be correct behavior.
- "Regression" is only the label for met on the base and missed on the change. Before you call it a regression in your change, confirm that:
  - each label is the build you say it is, and these arguments ask both builds for the same task
  - the source requires the property that failed, and the evidence shows that this property failed
  - the requirement was not changed on purpose
  - the miss does not come from setup, such as a file or variable the program needs and did not get
  - the supporting cases came out as you predicted; if a control failed, find out why first
- "Missed on both" does not show a shared cause.
- "Preserved" covers one input. It does not clear a branch.
- "Inconclusive" means at least one side was blocked, for example because a program was missing. The other side may still have run.
- Report what was recorded, and mark any cause or missing output you infer as an inference.

### Use your own programs

Replace the labels and paths with your two builds, and put the arguments in both places. For a check with `"arguments": ["--sep", ", "]`:

```bash
"$NAURO/.venv/bin/python" "$NAURO/scripts/qa_check.py" CHECK.json \
    base /abs/base/mytool changed /abs/changed/mytool -- --sep ', ' > report-2.json
```
