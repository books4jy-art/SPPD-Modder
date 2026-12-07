/*
 * A local stand-in for an SPPDPS server with the extension, for end-to-end tests with Canvas
 * (tests/test_operator_bridge.py). It mounts the admin route exactly as SPPDPS does and serves
 * the bridge over a COPY of the mock records. It only listens on 127.0.0.1.
 *
 *   CANVAS_ADMIN_TOKEN=... CANVAS_BRIDGE_CONFIG=<dir>/canvas-bridge.mock.json npx ts-node tests/mock-server.ts
 *
 * Prints "PORT <n>" when ready.
 */
/* eslint-disable @typescript-eslint/no-require-imports */
const express = require("express");

process.env.CANVAS_DATA_SOURCE = "bridge";
const route = require("../Source/Routes/CanvasAdmin").default;

const app = express().use(express.json({ limit: "10mb" }));
app.use(route.DefaultAPI, route.App);
const server = app.listen(Number(process.env.PORT ?? 0), "127.0.0.1", () => {
  console.log(`PORT ${server.address().port}`);
});
