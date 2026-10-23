import { derived } from 'svelte/store';
import {
  analysisState, analysisJobRunning, analysisProgress,
  questionState, questionJobRunning, questionProgress, questionAnswerSeen,
  meetingTab, view,
} from './store.js';

function pctOf([done, total]) {
  return total > 1 ? Math.min(100, Math.round((done / total) * 100)) : null;
}

// Background generation entries shared by the BackgroundJobs list and the
// titlebar activity pill. A running job is always narrated either by its
// tab's own progress card or by an entry here — and the entry always offers
// Cancel, so a job for another meeting, one that outlived a recording start,
// or one running while History is open stays stoppable (BUG-038).
export const backgroundJobs = derived(
  [
    analysisState, analysisJobRunning, analysisProgress,
    questionState, questionJobRunning, questionProgress, questionAnswerSeen,
    meetingTab, view,
  ],
  ([
    $analysisState, $analysisJobRunning, $analysisProgress,
    $questionState, $questionJobRunning, $questionProgress, $questionAnswerSeen,
    $meetingTab, $view,
  ]) => {
    const analyzing = $analysisState === 'running';
    const asking = $questionState === 'running';
    // Leaving through the nav (recorder/history) keeps meetingTab pointing at
    // the tab, which must not count as "watching it".
    const onQuestionsTab = $view === 'transcript' && $meetingTab === 'questions';
    const onSummaryTab = $view === 'transcript' && $meetingTab === 'summary';
    // `load_meeting` re-points the workspace states at the opened meeting, so
    // a tab's own card covers the entry only while that tab tracks the run; a
    // job for another meeting keeps its entry even on its tab.
    const summary = (analyzing || $analysisJobRunning) && !(onSummaryTab && analyzing);
    const question = (asking || $questionJobRunning) && !(onQuestionsTab && asking);
    const readyAway = $questionState === 'ready' && !$questionAnswerSeen && !onQuestionsTab;
    return {
      onQuestionsTab,
      summary,
      question,
      // The ready announcement yields to a running question's Cancel.
      readyAway: readyAway && !question,
      // The two jobs run in parallel (separate slots), so both entries — and
      // both Cancels — can be visible at once. A single-request job
      // (total <= 1) has no meaningful percent.
      summaryPct: pctOf($analysisProgress),
      questionPct: pctOf($questionProgress),
      count: Number(summary) + Number(question) + Number(readyAway && !question),
    };
  },
);
