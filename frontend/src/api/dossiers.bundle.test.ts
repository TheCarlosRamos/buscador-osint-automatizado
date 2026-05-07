// @vitest-environment node

import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, readdirSync, rmSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { afterAll, beforeAll, describe, expect, it } from 'vitest';

// Only run bundle regression tests explicitly via RUN_BUNDLE_TESTS=1 npm run test:run
// to avoid paying full production-build cost (~10–60s) on every test collection.
describe.skipIf(!process.env.RUN_BUNDLE_TESTS)(
  'mock dossiers bundle regression',
  () => {
    let buildDir: string;

    beforeAll(() => {
      buildDir = mkdtempSync(
        path.join(os.tmpdir(), 'frontend-mock-dossiers-bundle-'),
      );

      execFileSync(
        process.execPath,
        [path.resolve(process.cwd(), 'node_modules', 'vite', 'bin', 'vite.js'), 'build', '--outDir', buildDir, '--emptyOutDir'],
        {
          cwd: process.cwd(),
          stdio: 'pipe',
          encoding: 'utf8',
        },
      );
    });

    afterAll(() => {
      rmSync(buildDir, { recursive: true, force: true });
    });

    function readAssetsDir(): string[] {
      return readdirSync(path.join(buildDir, 'assets'));
    }

    function readIndexBundles(): string {
      const assetsDir = path.join(buildDir, 'assets');
      const indexFiles = readAssetsDir().filter((file) => /^index-.*\.js$/.test(file));

      return indexFiles
        .map((file) => readFileSync(path.join(assetsDir, file), 'utf8'))
        .join('\n');
    }
  it('emits a separate chunk for the mock dossiers fixture', () => {
    expect(readAssetsDir()).toEqual(
      expect.arrayContaining([
        expect.stringMatching(/^mock-dossiers-data-.*\.js$/),
      ]),
    );
  });

    it('keeps the fixture text out of the main index bundle', () => {
      const indexBundle = readIndexBundles();

      expect(indexBundle).not.toContain('Acme Ltda');
    });
  },
);