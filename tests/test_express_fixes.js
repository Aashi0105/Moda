/**
 * Express security, auth, proxy, and UI tests for F-01, F-02, F-04, F-05, F-09, F-12, and F-13.
 * Run with: node tests/test_express_fixes.js
 */

const assert = require('assert');
const http = require('http');
const fs = require('fs');
const os = require('os');
const path = require('path');
const zlib = require('zlib');
const crypto = require('crypto');
const { spawn, execFileSync } = require('child_process');

const ROOT_DIR = path.resolve(__dirname, '..');

function crc32(buf) {
    let crc = 0xffffffff;
    for (let i = 0; i < buf.length; i++) {
        crc ^= buf[i];
        for (let j = 0; j < 8; j++) {
            crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
        }
    }
    return (crc ^ 0xffffffff) >>> 0;
}

function makePngChunk(type, data) {
    const typeBuf = Buffer.from(type, 'ascii');
    const lenBuf = Buffer.alloc(4);
    lenBuf.writeUInt32BE(data.length, 0);
    const crcBuf = Buffer.alloc(4);
    crcBuf.writeUInt32BE(crc32(Buffer.concat([typeBuf, data])), 0);
    return Buffer.concat([lenBuf, typeBuf, data, crcBuf]);
}

function createLargePngBase64(width = 850, height = 850) {
    const sig = Buffer.from('89504e470d0a1a0a', 'hex');
    const ihdr = Buffer.alloc(13);
    ihdr.writeUInt32BE(width, 0);
    ihdr.writeUInt32BE(height, 4);
    ihdr[8] = 8;
    ihdr[9] = 2;

    const rowSize = 1 + width * 3;
    const raw = crypto.randomBytes(rowSize * height);
    for (let y = 0; y < height; y++) {
        raw[y * rowSize] = 0;
    }
    const compressed = zlib.deflateSync(raw, { level: 1 });

    const pngBuf = Buffer.concat([
        sig,
        makePngChunk('IHDR', ihdr),
        makePngChunk('IDAT', compressed),
        makePngChunk('IEND', Buffer.alloc(0))
    ]);
    assert(pngBuf.length > 1024 * 1024, `Expected >1MB PNG, got ${pngBuf.length}`);
    return pngBuf.toString('base64');
}

function httpRequest(port, method, urlPath, bodyObj = null, extraHeaders = {}) {
    return new Promise((resolve, reject) => {
        const bodyStr = bodyObj !== null ? JSON.stringify(bodyObj) : null;
        const headers = { ...extraHeaders };
        if (bodyStr !== null) {
            headers['Content-Type'] = 'application/json';
            headers['Content-Length'] = Buffer.byteLength(bodyStr);
        }
        const req = http.request({ hostname: '127.0.0.1', port, path: urlPath, method, headers }, (res) => {
            let data = '';
            res.on('data', chunk => { data += chunk; });
            res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body: data }));
        });
        req.on('error', reject);
        if (bodyStr !== null) req.write(bodyStr);
        req.end();
    });
}

async function waitForServer(port, urlPath = '/', extraHeaders = {}, timeoutMs = 15000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
        try {
            const res = await httpRequest(port, 'GET', urlPath, null, extraHeaders);
            if (res.status > 0) return;
        } catch (e) {}
        await new Promise(r => setTimeout(r, 200));
    }
    throw new Error(`Server on port ${port} did not become ready within ${timeoutMs}ms`);
}

async function run() {
    const NODE_PORT = 3098;
    const PY_PORT = 5098;
    const NODE_DOWN_PORT = 3097;
    const NODE_PROD_PORT = 3096;
    const PY_DOWN_PORT = 5999; // Unused port simulating Python offline

    const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'moda-express-test-'));
    const tempDbPath = path.join(tempDir, 'wardrobe.db');
    const tempInventoryPath = path.join(tempDir, 'inventory.json');
    const tempWardrobePath = path.join(tempDir, 'wardrobe.json');
    fs.copyFileSync(path.join(ROOT_DIR, 'data', 'inventory.json'), tempInventoryPath);
    fs.copyFileSync(path.join(ROOT_DIR, 'data', 'wardrobe.json'), tempWardrobePath);

    const TEST_STAFF_USER = 'staff';
    const TEST_STAFF_PASS = 'test-staff-pass-' + crypto.randomBytes(8).toString('hex');
    const TEST_INTERNAL_TOKEN = 'test-internal-' + crypto.randomBytes(16).toString('hex');
    const TEST_SESSION_SECRET = crypto.randomBytes(32).toString('hex');
    const ALLOWED_ORIGINS = `http://localhost:${NODE_PORT},http://127.0.0.1:${NODE_PORT}`;

    const sharedEnv = {
        ...process.env,
        PORT: String(NODE_PORT),
        LANGGRAPH_PORT: String(PY_PORT),
        STAFF_USERNAME: TEST_STAFF_USER,
        STAFF_PASSWORD: TEST_STAFF_PASS,
        STAFF_SESSION_SECRET: TEST_SESSION_SECRET,
        INTERNAL_API_TOKEN: TEST_INTERNAL_TOKEN,
        ALLOWED_ORIGINS,
        MODA_DB_PATH: tempDbPath,
        MODA_INVENTORY_JSON_PATH: tempInventoryPath,
        MODA_WARDROBE_JSON_PATH: tempWardrobePath,
        PYTHONUNBUFFERED: '1'
    };

    execFileSync('python', ['setup_db.py'], { cwd: ROOT_DIR, env: sharedEnv });

    const pyProc = spawn('python', ['-u', 'api.py'], {
        cwd: ROOT_DIR,
        env: sharedEnv,
        stdio: 'ignore'
    });
    const nodeProc = spawn(process.execPath, ['server.js'], {
        cwd: ROOT_DIR,
        env: sharedEnv,
        stdio: 'ignore'
    });
    const nodeDownProc = spawn(process.execPath, ['server.js'], {
        cwd: ROOT_DIR,
        env: { ...sharedEnv, PORT: String(NODE_DOWN_PORT), LANGGRAPH_PORT: String(PY_DOWN_PORT) },
        stdio: 'ignore'
    });
    const nodeProdProc = spawn(process.execPath, ['server.js'], {
        cwd: ROOT_DIR,
        env: { ...sharedEnv, PORT: String(NODE_PROD_PORT), NODE_ENV: 'production' },
        stdio: 'ignore'
    });

    const createdFiles = [];

    try {
        await waitForServer(NODE_PORT, '/');
        await waitForServer(PY_PORT, '/health', { 'X-Internal-Token': TEST_INTERNAL_TOKEN });
        await waitForServer(NODE_DOWN_PORT, '/');
        await waitForServer(NODE_PROD_PORT, '/');

        // 1. F-01: Unauthenticated access to /staff and /api/staff/* must return 401; login/logout works; Python requires token
        console.log('[Test F-01] Checking staff authentication, cookie, logout, and internal token...');
        for (const staffRoute of ['/staff', '/staff.html', '/api/staff/products', '/api/staff/taxonomy']) {
            const unauth = await httpRequest(NODE_PORT, 'GET', staffRoute);
            assert.strictEqual(unauth.status, 401, `Expected 401 for unauthenticated GET ${staffRoute}, got ${unauth.status}`);
        }
        const unauthUpload = await httpRequest(NODE_PORT, 'POST', '/api/staff/upload-image', { filename: 'x.png', image_base64: 'abc' });
        assert.strictEqual(unauthUpload.status, 401, `Expected 401 for unauthenticated POST upload, got ${unauthUpload.status}`);

        // Direct Python endpoint without X-Internal-Token -> 401
        const pyNoToken = await httpRequest(PY_PORT, 'GET', '/api/staff/products');
        assert.strictEqual(pyNoToken.status, 401, `Expected 401 on Python without X-Internal-Token, got ${pyNoToken.status}`);

        // Bad login -> 401
        const badLogin = await httpRequest(NODE_PORT, 'POST', '/api/staff/login', {
            username: TEST_STAFF_USER,
            password: 'wrong-password'
        });
        assert.strictEqual(badLogin.status, 401, `Expected 401 for wrong password, got ${badLogin.status}`);

        // Valid login -> 200 + HttpOnly cookie
        const goodLogin = await httpRequest(NODE_PORT, 'POST', '/api/staff/login', {
            username: TEST_STAFF_USER,
            password: TEST_STAFF_PASS
        });
        assert.strictEqual(goodLogin.status, 200, `Expected 200 for valid login, got ${goodLogin.status}: ${goodLogin.body}`);
        const setCookie = goodLogin.headers['set-cookie'];
        assert(setCookie && setCookie.length > 0, 'Missing Set-Cookie on staff login');
        assert(setCookie[0].includes('HttpOnly'), 'Session cookie must be HttpOnly');
        assert(!setCookie[0].includes('; Secure'), 'Session cookie must not include Secure in local dev');
        const cookiePair = setCookie[0].split(';')[0];

        // Authenticated /staff and /api/staff/products -> 200
        const authStaff = await httpRequest(NODE_PORT, 'GET', '/staff', null, { Cookie: cookiePair });
        assert.strictEqual(authStaff.status, 200, `Expected 200 for authenticated /staff, got ${authStaff.status}`);
        const authProds = await httpRequest(NODE_PORT, 'GET', '/api/staff/products', null, { Cookie: cookiePair });
        assert.strictEqual(authProds.status, 200, `Expected 200 for authenticated /api/staff/products, got ${authProds.status}`);

        // Customer index.html must contain zero /staff links
        const indexHtmlContent = fs.readFileSync(path.join(ROOT_DIR, 'public', 'index.html'), 'utf8');
        assert(!indexHtmlContent.includes('/staff'), 'public/index.html must not contain /staff links');
        console.log('  PASS F-01 (auth + cookie + token + no /staff links)');

        // 2. F-02: Static file isolation (wardrobe.db, data/users.json, server.js, api.py return 404)
        console.log('[Test F-02] Checking static file isolation...');
        for (const blockedPath of ['/wardrobe.db', '/data/users.json', '/server.js', '/api.py']) {
            const r = await httpRequest(NODE_PORT, 'GET', blockedPath);
            assert.strictEqual(r.status, 404, `Expected 404 for ${blockedPath}, got ${r.status}`);
        }
        for (const okPath of ['/', '/uploads/blue_shirt.jpeg']) {
            const r = await httpRequest(NODE_PORT, 'GET', okPath);
            assert.strictEqual(r.status, 200, `Expected 200 for ${okPath}, got ${r.status}`);
        }
        console.log('  PASS F-02');

        // 3. F-04: 2 MB image upload succeeds when authenticated; >100KB still blocked on other routes
        console.log('[Test F-04] Checking 2 MB upload on /api/staff/upload-image...');
        const bigB64 = createLargePngBase64(850, 850);
        const upRes = await httpRequest(NODE_PORT, 'POST', '/api/staff/upload-image', {
            filename: 'phone_photo.png',
            image_base64: `data:image/png;base64,${bigB64}`
        }, { Cookie: cookiePair });
        assert.strictEqual(upRes.status, 200, `Expected 200 for 2MB upload, got ${upRes.status}: ${upRes.body}`);
        const upJson = JSON.parse(upRes.body);
        assert.strictEqual(upJson.success, true);
        if (upJson.image_path) createdFiles.push(upJson.image_path);

        const bigOther = await httpRequest(NODE_PORT, 'POST', '/recommend', {
            prompt: 'x'.repeat(250 * 1024)
        });
        assert.strictEqual(bigOther.status, 413, `Expected 413 for >100KB JSON on /recommend, got ${bigOther.status}`);
        console.log('  PASS F-04');

        // F-06: Staff product edit, stock +/- update, and soft archive via Express proxy
        console.log('[Test F-06] Checking Express proxy PATCH/DELETE product lifecycle...');
        const uniqueSku = 'TEST-EXPRESS-' + crypto.randomBytes(4).toString('hex').toUpperCase();
        const createdProdRes = await httpRequest(NODE_PORT, 'POST', '/api/staff/save-product', {
            product_id: uniqueSku,
            name: 'Express Test Linen Shirt',
            category: 'Top',
            subcategory: 'Shirt',
            color: 'White',
            pattern: 'Solid',
            formality: 'Casual',
            season: ['Summer'],
            available_sizes: ['M', 'L'],
            price: 49.5,
            stock_quantity: 4
        }, { Cookie: cookiePair });
        assert.strictEqual(createdProdRes.status, 200, `Expected 200 saving test product, got ${createdProdRes.status}: ${createdProdRes.body}`);
        const createdProd = JSON.parse(createdProdRes.body).product;
        assert(createdProd && createdProd.id, 'Saved product missing id');

        const patchRes = await httpRequest(NODE_PORT, 'PATCH', `/api/staff/products/${createdProd.id}`, {
            price: 55,
            stock_delta: -2,
            color: 'Navy',
            formality: 'Smart Casual',
            season: ['All Season']
        }, { Cookie: cookiePair });
        assert.strictEqual(patchRes.status, 200, `Expected 200 on PATCH product, got ${patchRes.status}: ${patchRes.body}`);
        const patchedProd = JSON.parse(patchRes.body).product;
        assert.strictEqual(Number(patchedProd.price), 55);
        assert.strictEqual(Number(patchedProd.stock_quantity), 2);
        assert.strictEqual(patchedProd.color, 'Navy');
        assert.strictEqual(patchedProd.formality, 'Smart Casual');
        assert(Array.isArray(patchedProd.season) && patchedProd.season.includes('All Season'));

        const delRes = await httpRequest(NODE_PORT, 'DELETE', `/api/staff/products/${createdProd.id}`, null, { Cookie: cookiePair });
        assert.strictEqual(delRes.status, 200, `Expected 200 on DELETE archive, got ${delRes.status}: ${delRes.body}`);
        const archivedProd = JSON.parse(delRes.body).product;
        assert.strictEqual(archivedProd.is_archived, 1);

        const listAfterArchive = await httpRequest(NODE_PORT, 'GET', '/api/staff/products', null, { Cookie: cookiePair });
        assert.strictEqual(listAfterArchive.status, 200);
        const listedProducts = JSON.parse(listAfterArchive.body).products || [];
        assert(!listedProducts.some((p) => p.id === createdProd.id), 'Archived product must not appear in default staff products list');

        const recAfterArchive = await httpRequest(NODE_PORT, 'POST', '/recommend', {
            query: 'casual outfit',
            occasion: 'Casual'
        });
        assert.strictEqual(recAfterArchive.status, 200, `Expected 200 on /recommend, got ${recAfterArchive.status}: ${recAfterArchive.body}`);
        const recPayload = JSON.parse(recAfterArchive.body);
        const recommendedIds = (recPayload.options || []).flatMap((opt) => (opt.items || []).map((it) => it.id));
        assert(!recommendedIds.includes(createdProd.id), 'Archived product must never appear in /recommend results');
        console.log('  PASS F-06 (Express CRUD & archive)');

        // Logout clears session -> /staff and /api/staff/products return 401 again
        const logoutRes = await httpRequest(NODE_PORT, 'POST', '/api/staff/logout', {}, { Cookie: cookiePair });
        assert.strictEqual(logoutRes.status, 200);
        const afterLogout = await httpRequest(NODE_PORT, 'GET', '/api/staff/products', null, {
            Cookie: logoutRes.headers['set-cookie'] ? logoutRes.headers['set-cookie'][0].split(';')[0] : ''
        });
        assert.strictEqual(afterLogout.status, 401, 'Expected 401 after logout');
        console.log('  PASS F-01 (logout)');

        // Production cookie Secure flag + Login rate limiting (429 after 5 failed attempts)
        console.log('[Test Security] Checking Secure cookie in NODE_ENV=production and login 429 rate limiting...');
        const prodGoodLogin = await httpRequest(NODE_PROD_PORT, 'POST', '/api/staff/login', {
            username: TEST_STAFF_USER,
            password: TEST_STAFF_PASS
        });
        assert.strictEqual(prodGoodLogin.status, 200);
        const prodCookie = prodGoodLogin.headers['set-cookie'];
        assert(prodCookie && prodCookie[0].includes('; Secure'), 'Session cookie must include Secure when NODE_ENV=production');

        for (let attempt = 1; attempt <= 5; attempt++) {
            const failRes = await httpRequest(NODE_PROD_PORT, 'POST', '/api/staff/login', {
                username: TEST_STAFF_USER,
                password: 'definitely-wrong-password'
            });
            assert.strictEqual(failRes.status, 401, `Attempt ${attempt} should return 401, got ${failRes.status}`);
        }
        const rateLimitedRes = await httpRequest(NODE_PROD_PORT, 'POST', '/api/staff/login', {
            username: TEST_STAFF_USER,
            password: 'definitely-wrong-password'
        });
        assert.strictEqual(rateLimitedRes.status, 429, `6th failed login must return 429, got ${rateLimitedRes.status}`);
        console.log('  PASS Security (Secure cookie + 429 rate limit)');

        // 4. F-05: Python down returns 503 (no hardcoded fallback); live /recommend excludes zero-stock
        console.log('[Test F-05] Checking Python-down 503 and zero-stock exclusion...');
        const downRes = await httpRequest(NODE_DOWN_PORT, 'POST', '/recommend', {
            occasion: 'Birthday',
            item_type: 'Complete Outfit',
            city: 'Vadodara'
        });
        assert.strictEqual(downRes.status, 503, `Expected 503 when Python is down, got ${downRes.status}: ${downRes.body}`);
        const downJson = JSON.parse(downRes.body);
        assert.strictEqual(downJson.success, false);
        assert(!downJson.top, '503 response must not include fallback top');
        assert(!downJson.outfit_options, '503 response must not include fallback outfit_options');

        // Live recommendation through Express -> Python must contain only in-stock DB items
        const liveRec = await httpRequest(NODE_PORT, 'POST', '/recommend', {
            occasion: 'Casual',
            item_type: 'Complete Outfit',
            city: 'Vadodara'
        });
        assert.strictEqual(liveRec.status, 200, `Expected 200 for live /recommend, got ${liveRec.status}: ${liveRec.body}`);
        const liveJson = JSON.parse(liveRec.body);
        assert.strictEqual(liveJson.success, true);
        for (const opt of (liveJson.outfit_options || [])) {
            for (const it of (opt.items || [])) {
                assert(it.id !== null && it.id !== undefined, `Recommended item ${it.name} missing DB id`);
                assert(Number(it.stock_quantity || it.stock || 0) > 0, `Out-of-stock item recommended: ${it.name}`);
            }
        }
        console.log('  PASS F-05');

        // 5. F-12: CORS restriction check
        console.log('[Test F-12] Checking CORS allowlist...');
        const badCors = await httpRequest(NODE_PORT, 'GET', '/', null, { Origin: 'https://evil.example.com' });
        assert(!badCors.headers['access-control-allow-origin'], 'Disallowed origin should not receive ACAO header');
        const okCors = await httpRequest(NODE_PORT, 'GET', '/', null, { Origin: `http://localhost:${NODE_PORT}` });
        assert.strictEqual(okCors.headers['access-control-allow-origin'], `http://localhost:${NODE_PORT}`);
        console.log('  PASS F-12');

        // 6. F-09 & F-13: Escaping, 503 UI message, inventory load error alert, 70% threshold
        console.log('[Test F-09 & F-13] Checking HTML escaping, 503 UI, inventory load error, 70% threshold...');
        const staffHtml = fs.readFileSync(path.join(ROOT_DIR, 'public', 'staff.html'), 'utf8');

        assert(indexHtmlContent.includes('function escapeHtml('), 'index.html missing escapeHtml helper');
        assert(indexHtmlContent.includes('escapeHtml(opt.title)'), 'index.html must escape opt.title');
        assert(indexHtmlContent.includes('escapeHtml(opt.rationale)'), 'index.html must escape opt.rationale');
        assert(indexHtmlContent.includes('escapeHtml(it.name)'), 'index.html must escape it.name');
        assert(indexHtmlContent.includes('Styling service unavailable, please ask a staff member'), 'index.html missing 503 service unavailable message');

        assert(!staffHtml.includes('innerHTML +='), 'staff.html still appends raw options via innerHTML +=');
        assert(!staffHtml.includes('tbody.innerHTML = sorted.map'), 'staff.html still builds table rows via innerHTML');
        assert(staffHtml.includes('pct < 70'), 'staff.html must use 70% threshold');
        assert(!staffHtml.includes('pct >= 75'), 'staff.html still uses 75% threshold');
        assert(staffHtml.includes('Failed to load shop inventory'), 'staff.html must show alert on inventory load failure');
        assert(staffHtml.includes('openEditModal('), 'staff.html missing Edit modal handler');
        assert(staffHtml.includes('adjustStock('), 'staff.html missing +/- stock handler');
        assert(staffHtml.includes('archiveProduct('), 'staff.html missing archive handler');
        assert(staffHtml.includes('inventorySearchInput'), 'staff.html missing search input');
        assert(staffHtml.includes('needsReviewFilter'), 'staff.html missing Needs Review filter');
        console.log('  PASS F-09 & F-13');

        console.log('ALL EXPRESS SECURITY & RELIABILITY TESTS PASSED');
    } finally {
        for (const f of createdFiles) {
            try { if (fs.existsSync(f)) fs.unlinkSync(f); } catch (e) {}
        }
        try { pyProc.kill(); } catch (e) {}
        try { nodeProc.kill(); } catch (e) {}
        try { nodeDownProc.kill(); } catch (e) {}
        try { nodeProdProc.kill(); } catch (e) {}
        try { fs.rmSync(tempDir, { recursive: true, force: true }); } catch (e) {}
    }
}

run().catch((err) => {
    console.error('TEST FAILED:', err);
    process.exit(1);
});
