# AIGC Agent Workflow

> **V1** — Five agents turn a one-line brief into a short product ad.<br>
> **V2** — Agent Video Studio, a Python SDK and CLI for revising individual shots, checking the result frame by frame and making several cuts of the same ad. [Try it locally](#quickstart)

## How I ended up writing this

In the [first README](https://github.com/MohsiChi/aigc-motivated-ADs-workflow/blob/94b3af03c08e249b4b9ca9baa0fac23bb27cc50c/README.md), I said this project grew out of one short film I'd helped make with AI. I should probably change “one” to “two” now.

In July 2026, my team made [*Black as Lacquer, Thin as Paper*](https://www.bilibili.com/video/BV1Brtg6AEgS/), a short film about Longshan eggshell black pottery. We researched the pottery, wrote the narration, planned the shots and typeset the whole thing in TeX. We used Jimeng to animate the stills, matching the last frame of each shot to the first of the next. We went through the clips one by one, sent the ones we didn't like back for another pass, and edited the film in Jianying.

I remember thinking how much time we could save if we were a little less fussy. Getting a keyframe I liked was a lottery. Getting a few good seconds of motion out of that keyframe meant playing the lottery all over again. With the narration, we ran the risk of polishing a line about a long-stemmed pottery cup until it sounded more poetic and said something a little less accurate.

For a product ad, I was willing to give up some of that control. I cared about getting the product details in, getting the ad out on time and getting the platform to put it in front of people.

So I split the work we'd done by hand among five agents. I'd type “Make an ad for these shoes” and they'd run through [the steps I'd laid out](app/core/workflow.py).

[Script](app/agents/script_agent.py) → [Prompts](app/agents/prompt_agent.py) → [Generation](app/agents/generation_agent.py) → [Review](app/agents/review_agent.py) → [Editing](app/agents/compose_agent.py) → `final.mp4`

That's V1. The job and each shot have separate state machines. A failed shot can go back for another pass. SQLite keeps the execution log. Each job gets a directory with numbered files and folders, from the brief to the final cut. The default demo uses placeholder images and FFmpeg camera moves. I haven't hooked up a production image-to-video model.

## Then I made a Bad Apple!! video

When I posted [*Bad Apple!! · Zhūshí*](https://www.bilibili.com/video/BV1rZ1ozfEx8/) on Bilibili, I called it a one-prompt video. I left the revision requests out of that count.

About 11 seconds into an early cut, Reimu closed her eyes and the apple came up a little too close to her mouth. It looked awkward to me. At 0:59, Youmu's sword bent. At 1:10, so did Komachi's scythe. The bit of code that made the hem of a dress flutter was making the blade flutter too.

I had a separate cover drawn. Then I went back through the footage, found the frame where the apple had just left her hand and decided I'd rather have a 3:4 crop of that.

So much for being less fussy.

I didn't use any of the five agents from V1. In the meantime, the underlying models had gotten remarkably good at writing code. A single general-purpose agent could call the image tools, write the renderer, lay out the timeline and run FFmpeg on the film in sections. I'd written a workflow so an agent could make a video. By the time I made *Bad Apple!!*, I could ask an agent for the video and it would write the workflow as it went.

I started to think about where I actually wanted to save time. I'm quite happy to spend time getting the apple the right distance from Reimu's face. But once I've pointed out a bent sword, I'd like the software to check every prop that went through the same bit of code. Do I really have to go back through the film, write down the timecodes for Marisa's broom, Sakuya's knives and Komachi's scythe, then watch the whole thing again to see what else the fix changed?

That's why I changed direction with [V2](docs/05-V2转型方案.md). I leave the workflow to the agent. I write the tools it calls. The project records which assets went into each shot, which shots share an effect, and what I've already signed off on. An agent starting a fresh session can pick up where I left off, find the shots an edit affects, render just those shots and compare both cuts frame by frame.

## Back to product ads

For [M1](docs/07-V2.0-M1开发与验收.md), I drew an insulated bottle in code and made a 15-second ad for it. Here's the sort of edit I had in mind.

> Move the `500 mL` label up a bit in the second shot. Don't cover the logo. I like everything else as it is.

| Original · y = 960 | Requested · y = 560 | Revised · y = 654 |
| :---: | :---: | :---: |
| ![The 500 mL label sits near the base of the bottle.](docs/images/cup-175-before.png) | ![The requested position would cover the logo.](docs/images/cup-175-request.png) | ![The label clears the logo by 24 pixels.](docs/images/cup-175-after.png) |

This is frame 175, counting from zero. The left and right images came from the two MP4s. The middle one is a preview of what would happen if the editor took my coordinates literally.

The logo's protected area ends at `y=630`. I asked for 24 pixels of clearance, so the closest safe position to `560` is `654`.

The 15-second ad has 375 frames at 25 fps. Studio only had to composite and re-encode the 200 frames in the second shot. The other 175 frames were byte-for-byte identical after decoding. I also checked the second shot **before encoding**. Every changed pixel fell inside the old or new label rectangle.

I tried [erasing just the lettering for one frame](tests/studio/test_regression.py). The background, tick marks and coordinates were all exactly right. The check on the decoded video caught the missing `500 mL` and reported `GLYPH_MISSING`.

[M2](docs/08-V2.0-M2开发与验收.md) lets me bring in a V1 job or local MP4s, put captions and transparent graphics on separate layers, and edit an effect in one shot or everywhere it's shared. If a caption is already baked into the MP4, I still need a clean source clip to replace it.

For [V2.1-M3](docs/09-V2.1-M3开发与验收.md), I made six 10-second ads for a Raspberry Pi 3 Model B+. I tried three openings and rendered each in portrait and square formats. For each cover I went back to the trick I used on *Bad Apple!!* and cropped a frame from the finished cut to 3:4.

| What I asked for | What changed | Frames re-encoded |
| --- | --- | ---: |
| Raise the caption 40 px in shot 2 of the A portrait cut. | Just that shot. All six covers stayed the same. | 90 |
| Update the price and its date in all six cuts. | Two shared end shots, one per aspect ratio, and the two covers that showed the price. | 170 |
| Check the lighting at frame 119 of the A portrait cut. | All six candidate cuts had the same fault. After approval, Studio reused the last good clips. | 0 |
| Move the logo out from under the platform controls in the square cuts. | One end shot shared by all three square cuts, plus one cover. | 85 |

I used the product photos and [historical prices](docs/10-V2.1-M3对照实验.md) for local tests only. None of these ads ran on a platform. The current template produces silent videos, and I've only tried it on small electronics.

## What if I just let the agent write a script?

I gave two agents in separate sessions the same source images, starting cuts and low-level rendering tools. Both could write scripts and reuse them in later rounds. One also had Studio. Each got three products and four rounds of revisions per product.

| [Results](docs/10-V2.1-M3对照实验.md) | Agent writing scripts | Agent with Studio |
| --- | ---: | ---: |
| Median time from request to independent verification | **64.73 s** | **123.09 s** |
| Total frames re-encoded during revisions | 1,035 | 1,035 |
| Changes outside the approved scope | 0 / 15,435 frames | 0 / 15,435 frames |
| Final deliverables that passed | 18 videos, 18 covers | 18 videos, 18 covers |
| Projects a fresh agent could edit without the chat history | 3 / 3 | 3 / 3 |

I was aiming to cut revision time by 30%. With Studio, the median went **up 90.1%**. I'd put a fair amount of work into avoiding unnecessary re-encodes. The agent writing its own scripts ended up re-encoding exactly as many frames. Studio spent a lot of time checking the files after the edit, again on export and once more after moving them to a new directory.

I tested the visual checks separately, mixing 63 deliberately faulty examples with 63 clean ones. Text and layout rules caught 18 of the faults. Comparing pixels brought that up to 45. Reading the price with OCR brought it to 54. For the other nine, Studio couldn't tell whether the printed markings had changed because it had no reference photo to compare them with.

Another agent looked at sampled frames and covers without knowing which side was which. All 18 pairs tied. Both sides had to match the same reference frames, so that tells me very little about which ad anyone would prefer. Next I want to cut down on duplicate checks within a single edit and [run the comparison again](scripts/m3_lab/protocol.md).

<a name="quickstart"></a>
<a name="v2-快速体验"></a>

## V2 quickstart

The bottle demo runs offline once you've installed the dependencies. You don't need API keys, product photos or the V1 server. Run the commands below in PowerShell from the repository root.

You'll need Python 3.10+, FFmpeg and FFprobe. The FFmpeg build needs H.264 decoding, `libx264`, `libx264rgb` and `framehash`. If the executables aren't on your `PATH`, set `STUDIO_FFMPEG` and `STUDIO_FFPROBE` to their full paths.

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py -X utf8 -m app.studio doctor
if ($LASTEXITCODE -ne 0) { throw "Resolve the issues reported by doctor before continuing." }
```

Render the first cut. The demo puts two requests in the project's `requests/` directory. Both ask for `y=560`. I use `strict.json` to check that Studio rejects the overlap. Expect `PROTECTED_OVERLAP` and exit code 3. The second request allows Studio to find the nearest safe position. Look for `applied_y=654` and `estimated_encoded_frames=200`.

```powershell
$root = "outputs/cup-" + [guid]::NewGuid().ToString("N").Substring(0, 8)
& $py -X utf8 -m app.studio demo --root $root
if ($LASTEXITCODE -ne 0) { throw "Could not render the first cut." }

& $py -X utf8 -m app.studio plan --root $root --request requests/strict.json
if ($LASTEXITCODE -ne 3) { throw "Expected the logo protection check to reject this request." }

$edit = "requests/raise-caption.json"
$plan = & $py -X utf8 -m app.studio plan --root $root --request $edit | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $plan.status -ne "ready") { throw "The edit plan is not ready." }
$plan | Select-Object old_y, requested_y, applied_y, affected_frames, estimated_encoded_frames
```

Keep the same PowerShell window open. `--expect-plan` ties the edit to the plan you just inspected. The last command opens a local review page where you can play both cuts in sync, step through them frame by frame and loop the transitions between shots.

```powershell
$result = & $py -X utf8 -m app.studio apply --root $root --request $edit --expect-plan $plan.plan_id | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw "Could not apply the edit." }
$check = & $py -X utf8 -m app.studio verify --root $root --revision $result.revision | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or -not $check.passed) { throw "Verification failed." }
$check.comparison | Select-Object changed_frames, unchanged_frames, outside_changed_pixels
Invoke-Item -LiteralPath "$root/$($result.review)"
```

The two copies of `final.mp4` are in `$root/revisions/r0001/` and `$root/revisions/r0002/`. If you're handing the project to someone else, copy the whole `$root` directory. The review page uses relative paths.

<details>
<summary>Make the same edit with the Python SDK</summary>

```python
from pathlib import Path
from uuid import uuid4
from app.studio import Studio

root = Path("outputs") / f"cup-{uuid4().hex[:8]}"
Studio.demo(root)
project = Studio.open(root)
edit = project.request("requests/raise-caption.json")
plan = project.plan(edit)
if plan["status"] == "ready" and plan["estimated_encoded_frames"] <= 200:
    result = project.apply(edit, expect_plan=plan["plan_id"])
    print(project.verify(result["revision"])["comparison"])
    print(root / result["review"])
```

The caller still has to turn “move it up a bit” into an edit request. The CLI reads a request file and writes one UTF-8 JSON object to stdout. The SDK raises `StudioError` on failure. See the [M1 notes](docs/07-V2.0-M1开发与验收.md) for the request format and recovery steps.

</details>

<details>
<summary>Import your footage or make six versions of an ad</summary>

- [Import a V1 job or local MP4s](docs/08-V2.0-M2开发与验收.md). The offline examples in [`accept_studio_m2.py`](scripts/accept_studio_m2.py) include a grapefruit soda ad and a motion graphics short. Set `STUDIO_FONT` to a font file with Chinese glyphs for the Chinese captions.
- [Prepare a brand and product manifest](docs/09-V2.1-M3开发与验收.md). Check it with `python -m app.studio campaign create --manifest <path> --dry-run`. The product photos, finished ads, covers and optional OCR model aren't in the repository. See [sources and licenses](docs/10-V2.1-M3对照实验.md) and [instructions for repeating the experiment](scripts/m3_lab/README.md).

```powershell
& $py -X utf8 -m app.studio campaign --help
& $py -X utf8 -m app.studio campaign schema
```

</details>

<details>
<summary>Run the original V1 shoe ad example</summary>

Use one process and one worker. The default setup uses placeholder images and FFmpeg to exercise the pipeline from storyboarding to export. V1 also has an optional text-to-image provider. See [`.env.example`](.env.example).

```powershell
$env:MOCK_LLM = "1"
$env:GEN_PROVIDER = "mock"
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Submit the job from a second PowerShell window. Repeat the last line to check progress.

```powershell
$url = "http://127.0.0.1:8000/api/v1/tasks"
$body = @{ topic = "Make an ad for these shoes."; scene_count = 2 } | ConvertTo-Json
$task = Invoke-RestMethod -Method Post -Uri $url -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($body))
Invoke-RestMethod -Uri "$url/$($task.task_id)" | ConvertTo-Json -Depth 8
```

I used two shots here. With `scene_count = 3`, the mock adds a stock closing shot whose prompt contains none of the English keywords. V1 retries it twice, logs a warning and still exports the video. The mock narration, some diagnostic messages and the review pages are in Chinese.

Once the job returns `SUCCEEDED`, open `outputs/<task_id>/06_final/final.mp4`. The same job directory contains `00_task.json` and folders `01_script/` through `05_review/` for the storyboard, prompts, keyframes, clips and review report.

</details>

## Tests

All 436 tests passed on my machine for [V2.1-M3](docs/09-V2.1-M3开发与验收.md), including the original 139 V1 tests. This command mocks the external generation services and uses local FFmpeg for actual video encoding and decoding.

```powershell
$env:PYTHON_DOTENV_DISABLED = "1"
$env:MOCK_LLM = "1"
$env:GEN_PROVIDER = "mock"
& .\.venv\Scripts\python.exe -X utf8 -m pytest -o addopts= -q
```

## Project notes and source code

The project notes and experiment write-ups are in Chinese.

- **V1** · [Original requirements](docs/01-PRD.md) · [Architecture](docs/02-架构设计.md) · [Related projects](docs/03-业界方案调研.md) · [Diagrams](docs/04-架构图解.md) · [Reliability fixes](docs/project-review-20261018.md) · [Development log](docs/dev-log.md)
- **V2** · [Why I changed direction](docs/05-V2转型方案.md) · [Developer handoff](docs/06-V2开发交接提示词.md) · [Shot editing](app/studio/) · [Timeline](app/studio/timeline/) · [Ad variants](app/studio/campaign/)
- **Verification** · [M1 single-shot edits](docs/07-V2.0-M1开发与验收.md) · [M2 shared effects and cuts](docs/08-V2.0-M2开发与验收.md) · [M3 six variants](docs/09-V2.1-M3开发与验收.md) · [Independent comparison and blind review](docs/10-V2.1-M3对照实验.md)

[MIT License](LICENSE)
