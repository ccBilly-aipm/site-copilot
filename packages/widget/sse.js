// Incremental Server-Sent Events (SSE) parser supporting arbitrary chunk boundaries and CRLF/LF.

export function createSSEParser(onEvent) {
  let buffer = "";

  function emitBlock(block) {
    let eventName = "message";
    const dataLines = [];
    for (const rawLine of block.split(/\r?\n/)) {
      if (!rawLine || rawLine.startsWith(":")) continue;
      if (rawLine.startsWith("event:")) {
        eventName = rawLine.slice(6).trim() || "message";
      } else if (rawLine.startsWith("data:")) {
        dataLines.push(rawLine.slice(5).replace(/^ /, ""));
      }
    }
    if (!dataLines.length) return;
    const rawData = dataLines.join("\n");
    let parsed;
    try {
      parsed = JSON.parse(rawData);
    } catch {
      return;
    }
    onEvent(eventName, parsed);
  }

  return {
    feed(chunk) {
      if (!chunk) return;
      buffer += chunk.replace(/\r\n/g, "\n");
      let boundary;
      while ((boundary = buffer.indexOf("\n\n")) >= 0) {
        const block = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        if (block.trim()) emitBlock(block);
      }
    },
    flush() {
      if (buffer.trim()) {
        emitBlock(buffer);
      }
      buffer = "";
    },
  };
}
