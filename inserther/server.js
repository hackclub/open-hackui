import express from 'express';
import crypto from 'crypto';
import dotenv from 'dotenv';
// Disable dotenv debug tips
dotenv.config({ debug: false });

const app = express();
const port = process.env.PORT || 1826;

app.use(express.json());

app.use(express.json({ limit: '50mb' }));
app.use(express.urlencoded({ limit: '50mb', extended: true }));



async function getApiKey(user) {
  try {
    const resp = await fetch(`https://auth.hackclub.com/api/v1/me`, {
      method: 'GET',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${user.token}`
      }
    });
    if (!resp.ok) throw new Error(`Status ${resp.status}`);
    const body = await resp.json();
    const slackId = body.identity.slack_id;

    const resp2 = await fetch(`https://ai.hackclub.com/internal/keys`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ slackId: slackId, name: 'Open HackUI' })
    });

    if (!resp2.ok) throw new Error(`Status ${resp2.status}`);
    const body2 = await resp2.json();
    return body2;
  } catch (err) {
    throw err;
  }
}

async function getDummyApiKey() {
  try {
    // const resp = await fetch(`https://inserther.matthiaz.dev/api/key`);
    // if (!resp.ok) throw new Error(`Status ${resp.status}`);
    // const body = await resp.json();
    // return body.apiKey;
    const amsterdamTime = new Intl.DateTimeFormat('en-GB', {
      timeZone: 'Europe/Amsterdam',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    }).format(new Date());
    const randomPart = crypto.randomUUID().replace(/-/g, '').slice(0, 24);
    const apiKey = `sk_${amsterdamTime}_${randomPart}`;
    return apiKey;
  } catch (err) {
    throw err;
  }
}

app.get('/api/key', async (req, res) => {
  res.json({ apiKey: await getDummyApiKey() });
});

app.listen(port, () => {
  console.log(`Inserther listening on port: ${port}`);
});