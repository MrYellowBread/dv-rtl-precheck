"""Exercise a generated offline RTL Precheck report in Chromium."""

import argparse
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


REPO = Path(__file__).resolve().parents[1]
RESULT = re.compile(r'<pre id="precheck-browser-result">(.*?)</pre>', re.DOTALL)

ERROR_CAPTURE = """<script>
window.precheckBrowserErrors = [];
window.addEventListener('error', (event) => {
  window.precheckBrowserErrors.push(event.message);
});
window.addEventListener('unhandledrejection', (event) => {
  window.precheckBrowserErrors.push(String(event.reason));
});
</script>
"""

INTERACTIONS = """<script>
window.addEventListener('load', async () => {
  const one = (query, root = document) => root.querySelector(query);
  const all = (query, root = document) => [...root.querySelectorAll(query)];
  const passed = [];
  let stage = 'report load';
  const assert = (condition, message) => {
    if (!condition) throw new Error(message);
  };
  const viewIsOpen = (view) => {
    const visible = all('#workspace > .view').filter((node) =>
      !node.hidden && getComputedStyle(node).display !== 'none');
    return visible.length === 1 && visible[0].id === view
      && one('.navigation [aria-current="page"]').hash === '#' + view;
  };
  const navigate = async (view) => {
    const link = one('.navigation a[href="#' + view + '"]');
    assert(link, 'missing navigation link for ' + view);
    if (location.hash !== link.hash) {
      const changed = new Promise((resolve) => window.addEventListener('hashchange', resolve, {once: true}));
      link.click();
      await changed;
    }
    assert(viewIsOpen(view), 'wrong visible section or navigation state for ' + view);
    assert(document.activeElement === one('#' + view + ' h1'), 'heading did not receive focus for ' + view);
  };
  const setField = (field, value, type = 'change') => {
    field.value = value;
    assert(field.value === value, 'field does not accept ' + value);
    field.dispatchEvent(new Event(type, {bubbles: true}));
  };
  const chosenStep = () => Number(one('#timeline .matrix thead .selected').dataset.step);
  const timelineFields = () => all('#timeline .toolbar select');
  const headingForComparison = () => one('#timeline .split section:nth-of-type(2) h2');
  const pickScenario = (view, id) => all('#' + view + ' [data-pick-scenario]')
    .find((field) => field.dataset.pickScenario === id);

  try {
    assert(one('#load-error').hidden && viewIsOpen('overview'), 'overview failed to render');
    const data = JSON.parse(one('#data').textContent);
    const scenarios = new Map(data.scenarios.map((item) => [item.id, item]));
    const fix = data.findings.find((item) =>
      item.fix && item.fix.diff && scenarios.get(item.scenario)?.steps?.length > 1
      && scenarios.get(item.fix.scenario)?.steps?.length);
    const gradeB = data.findings.find((item) => item.grade === 'B');
    assert(fix && gradeB, 'fixture needs a grade B finding and a fix with two recorded scenarios');
    const original = scenarios.get(fix.scenario);
    passed.push(stage);

    stage = 'navigation';
    for (const view of ['findings', 'stimuli', 'timeline', 'map', 'fixes', 'gaps', 'overview']) {
      await navigate(view);
    }
    passed.push(stage);

    stage = 'finding filters and evidence';
    await navigate('findings');
    const findingButtons = () => all('#findings tbody button');
    const findFinding = (id) => findingButtons().find((button) =>
      button.textContent.startsWith(id + ' · '));
    const gradeField = one('#findings .toolbar select');
    setField(gradeField, 'B');
    const gradeBIds = data.findings.filter((item) => item.grade === 'B').map((item) => item.id);
    assert(findingButtons().length && findingButtons().every((button) =>
      gradeBIds.some((id) => button.textContent.startsWith(id + ' · '))),
    'grade filter shows records outside grade B');
    const findingSearch = one('#findings input[type=search]');
    setField(findingSearch, gradeB.id, 'input');
    assert(findFinding(gradeB.id), 'grade B finding is missing from search results');
    setField(findingSearch, '__precheck_browser_no_match__', 'input');
    assert(!findingButtons().length && one('#findings .empty'), 'search failed to show its empty state');
    setField(gradeField, fix.grade);
    setField(findingSearch, fix.id, 'input');
    const finding = findFinding(fix.id);
    assert(finding, 'cannot open the selected finding');
    finding.click();
    assert(one('#finding-detail h2').textContent === (fix.title || fix.id), 'wrong finding detail opened');
    const note = '浏览器复核 <示例> & 回归';
    setField(one('#finding-detail .review-box select'), 'confirmed');
    setField(one('#finding-detail .review-box textarea'), note, 'input');
    passed.push(stage);

    stage = 'stimulus filters';
    await navigate('stimuli');
    const stimulusSearch = one('#stimuli input[type=search]');
    const [configField, statusField, pointField] = all('#stimuli .toolbar select');
    setField(configField, original.config || '');
    setField(statusField, original.status || '');
    setField(pointField, original.tp || '');
    setField(stimulusSearch, original.id, 'input');
    const exportedScenario = pickScenario('stimuli', original.id);
    assert(exportedScenario, 'combined filters lost the expected stimulus');
    assert(all('#stimuli [data-pick-scenario]').every((field) => {
      const item = scenarios.get(field.dataset.pickScenario);
      return (!configField.value || item.config === configField.value)
        && (!statusField.value || item.status === statusField.value)
        && (!pointField.value || item.tp === pointField.value);
    }), 'combined filters show unrelated stimuli');
    exportedScenario.click();
    assert(exportedScenario.checked, 'scenario could not be selected for export');
    setField(stimulusSearch, '__precheck_browser_no_match__', 'input');
    assert(!one('#stimuli [data-pick-scenario]'), 'stimulus search did not filter the rows');
    setField(stimulusSearch, original.id, 'input');
    assert(pickScenario('stimuli', original.id).checked, 'filtering lost the scenario selection');
    passed.push(stage);

    stage = 'timeline stepping and edge values';
    await navigate('timeline');
    setField(timelineFields()[0], original.id);
    assert(pickScenario('timeline', original.id).checked, 'scenario selection did not reach the timeline');
    const cycleControls = one('#timeline span[aria-live="polite"]').parentElement;
    const [previous, next] = all('button', cycleControls);
    assert(chosenStep() === 0 && previous.disabled && !next.disabled, 'incorrect initial cycle state');
    next.click();
    assert(chosenStep() === 1, 'next cycle did not move the matrix selection');
    previous.click();
    assert(chosenStep() === 0, 'previous cycle did not move the matrix selection');
    const changed = one('#timeline .matrix td.transition');
    assert(changed, 'fixture needs a signal that changes between the pre- and post-edge values');
    const signal = one('th', changed.parentElement).textContent;
    const index = Number(changed.dataset.step);
    const step = original.steps[index];
    const value = () => {
      const row = all('#timeline .matrix tbody tr').find((item) => one('th', item).textContent === signal);
      return one('td[data-step="' + index + '"] button > span', row).firstChild.textContent;
    };
    one('button', changed).click();
    assert(chosenStep() === index, 'clicking a signal did not select its cycle');
    assert(value() === String(step.pre[signal]) + ' → ' + String(step.post[signal]), 'combined edge value is wrong');
    setField(timelineFields()[1], 'pre');
    assert(value() === String(step.pre[signal]), 'pre-edge value is wrong');
    setField(timelineFields()[1], 'post');
    assert(value() === String(step.post[signal]), 'post-edge value is wrong');
    setField(timelineFields()[1], 'both');
    passed.push(stage);

    stage = 'fix diff and comparison';
    await navigate('fixes');
    setField(one('#fixes select'), fix.id);
    const diff = all('#fixes .diff > span').map((line) => line.textContent).join('\\n');
    assert(diff === fix.fix.diff.replace(/\\r\\n/g, '\\n'), 'displayed diff does not match the fix');
    const [, compare] = all('#fixes .actions button');
    assert(compare, 'fix has no comparison control');
    compare.click();
    assert(viewIsOpen('timeline'), 'fix comparison did not open the timeline');
    assert(timelineFields()[0].value === original.id && timelineFields()[2].value === fix.fix.scenario,
      'wrong scenarios selected for the fix comparison');
    const failure = fix.failure || fix.first;
    const failureIndex = original.steps.findIndex((item) => String(item.cycle) === String(failure));
    assert(chosenStep() === Math.max(0, failureIndex), 'comparison did not select the failure cycle');
    assert(headingForComparison()?.textContent.includes(fix.fix.scenario), 'repair comparison evidence is missing');
    setField(timelineFields()[2], '');
    assert(!headingForComparison(), 'closing comparison left reference evidence visible');
    passed.push(stage);

    stage = 'review download';
    const urls = new Map();
    const createObjectURL = URL.createObjectURL;
    URL.createObjectURL = (blob) => {
      const url = createObjectURL.call(URL, blob);
      urls.set(url, blob);
      return url;
    };
    let download;
    const captureDownload = (event) => {
      const anchor = event.target.closest('a[download]');
      if (!anchor) return;
      event.preventDefault();
      download = { name: anchor.download, blob: urls.get(anchor.href) };
    };
    document.addEventListener('click', captureDownload, true);
    try {
      one('#export-review').click();
    } finally {
      document.removeEventListener('click', captureDownload, true);
      URL.createObjectURL = createObjectURL;
    }
    assert(download?.name === 'review.json' && download.blob?.type === 'application/json',
      'export did not request a JSON download named review.json');
    const review = JSON.parse(await download.blob.text());
    assert(review.run === data.run && review.fingerprint === data.fingerprint, 'review lost report identity');
    assert(review.scenarios.length === 1 && review.scenarios[0] === original.id, 'review lost the scenario selection');
    assert(review.decisions.length === 1 && review.decisions[0].id === fix.id
      && review.decisions[0].decision === 'confirmed' && review.decisions[0].note === note,
    'review lost the finding decision or note');
    passed.push(stage);

    stage = 'offline resources and browser errors';
    assert(!performance.getEntriesByType('resource').some((resource) => /^https?:/i.test(resource.name)),
      'report requested an external resource');
    assert(!window.precheckBrowserErrors.length, window.precheckBrowserErrors.join('\\n'));
    passed.push(stage);
  } catch (error) {
    stage += ' failed: ' + error.message;
  } finally {
    const result = document.createElement('pre');
    result.id = 'precheck-browser-result';
    result.textContent = JSON.stringify({ passed, failure: passed.includes(stage) ? '' : stage });
    document.body.append(result);
  }
}, {once: true});
</script>
"""


def find_browser(override):
    if override:
        executable = shutil.which(override) or override
        return Path(executable).resolve() if Path(executable).is_file() else None
    for command in ("chrome", "msedge", "google-chrome", "chromium", "chromium-browser"):
        executable = shutil.which(command)
        if executable:
            return Path(executable).resolve()
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        directory = os.environ.get(variable)
        if not directory:
            continue
        for name in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
            executable = Path(directory) / name
            if executable.is_file():
                return executable
    return None


def run_browser(browser, source, log):
    head, head_close, body = source.partition("</head>")
    content, body_close, tail = body.rpartition("</body>")
    if not head_close or not body_close:
        raise ValueError("Expected a complete generated HTML report")
    log.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="precheck-browser-", dir=log.parent, ignore_cleanup_errors=True) as directory:
        scratch = Path(directory)
        report = scratch / "report.html"
        report.write_text(head + ERROR_CAPTURE + head_close + content + INTERACTIONS + body_close + tail, encoding="utf-8")
        command = [
            str(browser),
            "--headless",
            f"--user-data-dir={scratch / 'profile'}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--disable-extensions",
            "--no-proxy-server",
            "--host-resolver-rules=MAP * ~NOTFOUND",
            "--virtual-time-budget=5000",
            "--dump-dom",
            report.as_uri(),
        ]
        try:
            process = subprocess.run(
                command, capture_output=True, timeout=45, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as error:
            log.write_bytes((error.stdout or b"") + b"\n--- browser stderr ---\n" + (error.stderr or b""))
            raise
        log.write_bytes(process.stdout + b"\n--- browser stderr ---\n" + process.stderr)
    if process.returncode:
        raise ValueError(f"Browser exited with status {process.returncode}")
    marker = RESULT.search(process.stdout.decode("utf-8", errors="replace"))
    if not marker:
        raise ValueError("Browser did not finish the interaction checks")
    return json.loads(html.unescape(marker.group(1)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="Generated HTML report with two fix comparison traces")
    parser.add_argument("--browser", help="Path or command name for Chrome, Edge or Chromium")
    parser.add_argument("--log", type=Path, default=REPO / ".tmp/pc_browser.log")
    args = parser.parse_args()
    browser = find_browser(args.browser)
    if browser is None:
        parser.error("Chrome, Edge or Chromium was not found. Use --browser to supply its path.")
    log = args.log.resolve()
    try:
        result = run_browser(browser, args.report.read_text(encoding="utf-8-sig"), log)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"Browser check failed: {error}. Browser log: {log}", file=sys.stderr)
        return 1
    for check in result["passed"]:
        print(f"PASS {check}")
    if result["failure"]:
        print(f"FAIL {result['failure']}. Browser log: {log}", file=sys.stderr)
        return 1
    print(f"{len(result['passed'])} browser checks passed in {browser.name}. Browser log: {log}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
