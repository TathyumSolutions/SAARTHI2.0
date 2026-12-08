// Live & review: planned for later phases; explains what is coming.
export function init(el) {
    el.innerHTML = `<div class="gv-card ev-placeholder">
        <h3 class="ev-card-title">Live monitoring and human review <span class="gv-pill new">Coming in phases 2 and 3</span></h3>
        <p class="gv-muted">Phase 1 tests Saarthi before release: the simulator, datasets, suites, batch runs and comparisons.
            The next phases score real traffic after release.</p>
        <ul class="gv-muted" style="line-height:1.8;padding-left:18px">
            <li><strong>Live sampling (phase 2)</strong>: score a share of production questions with cheap rule-based evaluators,
                alert when a stage's pass rate drops, and spot drift by route and data source.</li>
            <li><strong>Review queue (phase 3)</strong>: people grade sampled answers and thumbs-down feedback. Their labels
                feed calibration datasets, so LLM judges keep agreeing with your reviewers.</li>
        </ul>
        <p class="gv-muted">Today you can already import thumbs-down questions from Query Logs on the Datasets tab and turn them into test cases.</p>
    </div>`;
}
