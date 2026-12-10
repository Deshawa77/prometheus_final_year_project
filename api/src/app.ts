import express, { type Request, type Response } from "express";
import { pinoHttp } from "pino-http";
import type { Pool } from "pg";

export interface AppDeps {
  pool: Pool;
}

export function buildApp(deps: AppDeps) {
  const app = express();

  app.use(express.json());
  app.use(pinoHttp());

  app.get("/health", (_req: Request, res: Response) => {
    res.json({ ok: true });
  });

  return app;
}
