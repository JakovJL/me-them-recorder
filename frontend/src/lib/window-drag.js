// Moving the frameless window with the mouse: the title bar and the Ghost
// header both start a drag here.
//
// pywebview's own `.pywebview-drag-region` support binds its mousedown
// listener once, when the page finishes loading, to the elements that exist
// at that moment. The title bar is rebuilt every time Ghost mode ends, and
// the rebuilt element never got that listener, so the window stopped moving.
// Binding the listeners on each press keeps dragging alive across remounts.
//
// The move itself stays pywebview's: the same `pywebviewMoveWindow` callback
// its drag script sends, which moves the native window on the UI thread.

let activeStop = null;

function moveCallback() {
  const bridge = typeof window !== 'undefined' ? window.pywebview : null;
  return typeof bridge?._jsApiCallback === 'function'
    ? bridge._jsApiCallback.bind(bridge)
    : null;
}

/**
 * Start moving the window from a mousedown event. Only the primary button
 * drags. Returns true when a drag started.
 */
export function startWindowDrag(event) {
  if (!event || event.button !== 0) return false;
  const send = moveCallback();
  if (!send) return false;
  stopWindowDrag();
  event.preventDefault();
  // The pressed point inside the window stays under the cursor: the window's
  // top-left corner is the cursor's screen position minus that offset.
  const offsetX = event.clientX;
  const offsetY = event.clientY;

  function onMove(moveEvent) {
    // A release that never reached the page (the window lost the mouse
    // mid-drag) ends the drag instead of letting a plain hover move it.
    if (!(moveEvent.buttons & 1)) {
      stop();
      return;
    }
    send('pywebviewMoveWindow', [moveEvent.screenX - offsetX, moveEvent.screenY - offsetY], 'move');
  }

  function stop() {
    window.removeEventListener('mousemove', onMove, true);
    window.removeEventListener('mouseup', stop, true);
    if (activeStop === stop) activeStop = null;
  }

  window.addEventListener('mousemove', onMove, true);
  window.addEventListener('mouseup', stop, true);
  activeStop = stop;
  return true;
}

/** End the current drag, if any (component teardown, mode switches). */
export function stopWindowDrag() {
  activeStop?.();
}
