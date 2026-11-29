#!/usr/bin/env node
/**
 * Cross-platform runner for Moda:
 * Starts both Python LangGraph API (port 5000) and Node.js Express server (port 3000),
 * prints the application URLs, and cleanly stops both processes on Ctrl+C.
 */

const { spawn, spawnSync } = require('child_process');
const path = require('path');
const fs = require('fs');
const net = require('net');
const readline = require('readline');

// Load environment variables from .env if present
const envPath = path.join(__dirname, '.env');
if (fs.existsSync(envPath)) {
    try {
        const content = fs.readFileSync(envPath, 'utf8');
        content.split(/\r?\n/).forEach(line => {
            const trimmed = line.trim();
            if (trimmed && !trimmed.startsWith('#')) {
                const eq = trimmed.indexOf('=');
                if (eq > 0) {
                    const k = trimmed.substring(0, eq).trim();
                    const v = trimmed.substring(eq + 1).trim().replace(/(^["']|["']$)/g, '');
                    if (process.env[k] === undefined) {
                        process.env[k] = v;
                    }
                }
            }
        });
    } catch (e) {}
}

function checkPortAvailable(port) {
    return new Promise((resolve) => {
        const server = net.createServer()
            .once('error', () => resolve(false))
            .once('listening', () => {
                server.once('close', () => resolve(true)).close();
            })
            .listen(port);
    });
}

async function findAvailablePort(preferredPort, fallbackPort) {
    const isPreferredFree = await checkPortAvailable(preferredPort);
    if (isPreferredFree) return preferredPort;
    const isFallbackFree = await checkPortAvailable(fallbackPort);
    if (isFallbackFree) {
        console.log(`[Moda] Port ${preferredPort} is in use; automatically using port ${fallbackPort}.`);
        return fallbackPort;
    }
    return preferredPort;
}

function getPythonCommand() {
    if (process.env.PYTHON) return process.env.PYTHON;
    const candidates = process.platform === 'win32'
        ? ['python', 'py', 'python3']
        : ['python3', 'python'];
    for (const cmd of candidates) {
        try {
            const res = spawnSync(cmd, ['--version'], { stdio: 'ignore' });
            if (res.status === 0) return cmd;
        } catch (e) {}
    }
    return process.platform === 'win32' ? 'python' : 'python3';
}

async function main() {
    const rawPort = parseInt(process.env.PORT || '3000', 10);
    const PORT = await findAvailablePort(rawPort, 3001);
    process.env.PORT = String(PORT);

    const rawLanggraphPort = parseInt(process.env.LANGGRAPH_PORT || '5000', 10);
    const LANGGRAPH_PORT = await findAvailablePort(rawLanggraphPort, 5001);
    process.env.LANGGRAPH_PORT = String(LANGGRAPH_PORT);

    const pythonCmd = getPythonCommand();

    console.log('===============================================================');
    console.log('  🌸 Moda — AI Styling Assistant & Staff Inventory System');
    console.log('===============================================================');
    console.log(`  🛍️  Customer Stylist:   http://localhost:${PORT}`);
    console.log(`  🏷️  Staff Portal:       http://localhost:${PORT}/staff`);
    console.log(`  🤖  Python LangGraph:   http://localhost:${LANGGRAPH_PORT}/recommend`);
    console.log('===============================================================');
    console.log('Press Ctrl+C at any time to shut down both servers.\n');

    // 1. Spawn Python LangGraph backend
    const pyProcess = spawn(pythonCmd, ['-u', 'api.py'], {
        cwd: __dirname,
        stdio: 'inherit',
        env: { ...process.env, PYTHONUNBUFFERED: '1' }
    });

    // 2. Spawn Node.js Express server
    const nodeProcess = spawn(process.execPath, ['server.js'], {
        cwd: __dirname,
        stdio: 'inherit',
        env: process.env
    });

    let isShuttingDown = false;

    function terminate(proc) {
        if (!proc || !proc.pid) return;
        try {
            if (process.platform === 'win32') {
                spawnSync('taskkill', ['/pid', String(proc.pid), '/T', '/F'], { stdio: 'ignore' });
            } else {
                proc.kill('SIGTERM');
            }
        } catch (e) {}
    }

    function shutdown() {
        if (isShuttingDown) return;
        isShuttingDown = true;
        console.log('\n🛑 Shutting down Moda servers...');
        terminate(pyProcess);
        terminate(nodeProcess);
        setTimeout(() => process.exit(0), 400);
    }

    // Windows readline wrapper for reliable Ctrl+C
    if (process.platform === 'win32') {
        const rl = readline.createInterface({
            input: process.stdin,
            output: process.stdout
        });
        rl.on('SIGINT', () => {
            process.emit('SIGINT');
        });
    }

    process.on('SIGINT', shutdown);
    process.on('SIGTERM', shutdown);
    process.on('exit', () => {
        terminate(pyProcess);
        terminate(nodeProcess);
    });

    pyProcess.on('exit', (code) => {
        if (!isShuttingDown && code !== null && code !== 0) {
            console.error(`[Python API exited with code ${code}]`);
        }
    });

    nodeProcess.on('exit', (code) => {
        if (!isShuttingDown && code !== null && code !== 0) {
            console.error(`[Node server exited with code ${code}]`);
        }
    });
}

main().catch(err => {
    console.error('Failed to start Moda:', err);
    process.exit(1);
});
