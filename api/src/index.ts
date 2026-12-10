import path from "node:path";
import dotenv from "dotenv";
import { Pool } from "pg";
import { buildApp } from "./app.js";

dotenv.config({ path: path.resolve(process.cwd(), "../.env") });

const pool = new Pool({
  connectionString: process.env.DATABASE_URL,
});

const app = buildApp({ pool });

const port = Number(process.env.PORT) || 8080;

app.listen(port, () => {
  console.log(`Server is running on http://localhost:${port}`);
});
