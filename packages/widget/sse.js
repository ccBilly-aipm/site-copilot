// Incremental Server-Sent Events (SSE) parser supporting arbitrary chunk boundaries and split CRLF frames.

export function createSSEParser(onEvent) {
  let buffer = "";

  function emitBlock(block) {
    let eventName = "message";
    const dataLines = [];
    for (const rawLine of block.split("\n")) {
      const line = rawLine.endsWith("\r") ? rawLine.slice(0, -1) : rawLine;
      if (!line || line.startsWith(":")) continue;
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim() || "message";
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).replace(/^ /, ""));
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
      // Append raw chunk first, THEN normalize \r\n so a CR/LF split across chunk boundaries
      // is reunited before delimiter detection.
      buffer = (buffer + chunk).replace(/\r\n/g, "\n");
      let boundary;
      while ((boundary = buffer.indexOf("\n\n")) >= 0) {
        const block = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        if (block.trim()) emitBlock(block);
      }
    },
    flush() {
      const normalized = buffer.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
      buffer = "";
      if (!normalized.trim()) return;
      for (const block of normalized.split("\n\n")) {
        if (block.trim()) emitBlock(block);
      }
    },
  };
}
