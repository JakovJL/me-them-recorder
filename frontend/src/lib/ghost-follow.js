// Sticky bottom for the Ghost live transcript. The scroller follows new text;
// a manual scroll into history pauses that only temporarily: once the reader
// has left the scroller alone for GHOST_FOLLOW_RETURN_MS and something new has
// arrived meanwhile, it returns to the latest line and follows again. Silence
// never yanks the reader back, and a held pointer (scrollbar drag, text
// selection in progress) or a live selection postpones the return.

export const GHOST_FOLLOW_RETURN_MS = 6000;
export const GHOST_FOLLOW_RECHECK_MS = 1000;
// Distance from the bottom that still counts as "at the latest line".
export const GHOST_FOLLOW_BOTTOM_PX = 24;

export function createGhostFollow({
  now = () => Date.now(),
  returnMs = GHOST_FOLLOW_RETURN_MS,
  recheckMs = GHOST_FOLLOW_RECHECK_MS,
} = {}) {
  let following = true;
  let pendingNew = false;
  let holding = false;
  let lastInteraction = 0;

  return {
    get following() {
      return following;
    },
    get pendingNew() {
      return pendingNew;
    },
    // The reader scrolled (or dragged) away from the bottom, or kept
    // interacting while away: restart the reading pause.
    leave() {
      following = false;
      lastInteraction = now();
    },
    // The scroller reached the latest line, by the reader or by a return.
    arrive() {
      following = true;
      pendingNew = false;
    },
    // Pointer pressed inside the scroller (scrollbar drag or selecting text).
    // Releasing it counts as the latest interaction.
    hold(active) {
      holding = Boolean(active);
      if (!holding && !following) lastInteraction = now();
    },
    // New committed or gray text. Returns 'scroll' while following.
    noteContent() {
      if (following) return 'scroll';
      pendingNew = true;
      return 'wait';
    },
    // What the scroller should do now: 'idle' (nothing to schedule),
    // 'return' (go to the latest line now) or 'wait' after `delay` ms.
    check({ selection = false } = {}) {
      if (following || !pendingNew) return { action: 'idle' };
      if (holding || selection) return { action: 'wait', delay: recheckMs };
      const elapsed = now() - lastInteraction;
      if (elapsed >= returnMs) return { action: 'return' };
      return { action: 'wait', delay: returnMs - elapsed };
    },
  };
}
