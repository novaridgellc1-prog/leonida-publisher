#!/usr/bin/env python3
"""Upload a rendered short to YouTube via the YouTube Data API v3.

Auth: one-time OAuth consent in a browser, then the refresh token in
TOKEN_PATH keeps every later upload headless.

  yt_upload.py --selfcheck              validate all meta/*.json, no network
  yt_upload.py --auth folktales         sign one channel in, no upload
  yt_upload.py meta/short1.json         upload one
  yt_upload.py meta/*.json              upload a batch

Each channel has its own token; a meta file picks one with "channel"
(default "receipts"). At consent, choose that channel in Google's picker.
"""
import json, os, sys, glob, time

HERE = os.path.dirname(os.path.abspath(__file__))
SCOPES = ['https://www.googleapis.com/auth/youtube.upload']
CHANNELS = {'receipts', 'folktales', 'money', 'clips', 'clips-es', 'clips-pt'}


def token_path(channel):
    return os.path.join(HERE, f'.yt-token-{channel}.json')

# YouTube Data API v3 hard limits -- exceeding any of these is a 400, not a warning.
MAX_TITLE, MAX_DESC, MAX_TAG_CHARS = 100, 5000, 500
VALID_PRIVACY = {'public', 'unlisted', 'private'}


def validate(meta, path):
    """Return a list of blocking problems with one metadata file."""
    errs = []
    title = meta.get('title', '')
    if not title:
        errs.append('title is empty')
    if len(title) > MAX_TITLE:
        errs.append(f'title is {len(title)} chars, max {MAX_TITLE}')
    if '<' in title or '>' in title:
        errs.append('title contains < or >, which YouTube rejects')
    if len(meta.get('description', '')) > MAX_DESC:
        errs.append(f'description is {len(meta["description"])} chars, max {MAX_DESC}')
    tags = meta.get('tags', [])
    # YouTube counts the whole tag list against one 500-char budget.
    if sum(len(t) for t in tags) + max(0, len(tags) - 1) > MAX_TAG_CHARS:
        errs.append(f'tags total {sum(len(t) for t in tags)} chars, max {MAX_TAG_CHARS}')
    if meta.get('privacyStatus') not in VALID_PRIVACY:
        errs.append(f'privacyStatus must be one of {sorted(VALID_PRIVACY)}')
    if meta.get('channel', 'receipts') not in CHANNELS:
        errs.append(f'channel must be one of {sorted(CHANNELS)}')
    if 'madeForKids' not in meta:
        errs.append('madeForKids is required (YouTube rejects uploads without it)')
    video = os.path.join(HERE, '..', meta.get('video', ''))
    if not meta.get('video'):
        errs.append('video path is missing')
    elif not os.path.isfile(video):
        errs.append(f'video not found: {os.path.normpath(video)}')
    return [f'{os.path.basename(path)}: {e}' for e in errs]


def client_secret_file(channel=None):
    """Find the OAuth client JSON. A channel with its own Cloud project (so its own upload
    quota) has upload/client_secret-<channel>.json; the rest share the first client found."""
    own = os.path.join(HERE, f'client_secret-{channel}.json')
    if channel and os.path.isfile(own):
        return own
    for pat in (os.path.join(HERE, 'client_secret*.json'),
                os.path.expanduser('~/Downloads/client_secret*.json')):
        hits = sorted(h for h in glob.glob(pat) if not os.path.basename(h).startswith('client_secret-clips-'))
        if hits:
            return hits[0]
    sys.exit('No client_secret*.json found. See upload/README.md step 2.')


def service(channel='receipts'):
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    creds = None
    tok = token_path(channel)
    if os.path.exists(tok):
        creds = Credentials.from_authorized_user_file(tok, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            secret = client_secret_file(channel)
            print(f'Using OAuth client: {secret}')
            print(f'>>> In the Google window, pick the "{channel}" channel <<<', flush=True)
            # Loopback flow: opens a browser once, then the refresh token persists.
            creds = InstalledAppFlow.from_client_secrets_file(
                secret, SCOPES).run_local_server(port=0, open_browser=True)
        with open(tok, 'w') as fh:
            fh.write(creds.to_json())
        os.chmod(tok, 0o600)
    return build('youtube', 'v3', credentials=creds)


def upload(yt, meta, path):
    from googleapiclient.http import MediaFileUpload
    from googleapiclient.errors import HttpError

    video = os.path.normpath(os.path.join(HERE, '..', meta['video']))
    body = {
        'snippet': {
            'title': meta['title'],
            'description': meta['description'],
            'tags': meta.get('tags', []),
            'categoryId': str(meta.get('categoryId', 22)),
            **({'defaultLanguage': meta['language'], 'defaultAudioLanguage': meta['language']}
               if meta.get('language') else {}),
        },
        'status': {
            'privacyStatus': meta['privacyStatus'],
            'selfDeclaredMadeForKids': bool(meta['madeForKids']),
        },
    }
    media = MediaFileUpload(video, chunksize=4 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part='snippet,status', body=body, media_body=media)

    resp, tries = None, 0
    while resp is None:
        try:
            status, resp = req.next_chunk()
            if status:
                print(f'  {int(status.progress() * 100)}%', flush=True)
        except HttpError as e:
            # 5xx and 429 are retryable; 4xx means the request itself is wrong.
            if e.resp.status not in (429, 500, 502, 503, 504) or tries >= 5:
                raise
            tries += 1
            time.sleep(2 ** tries)
    vid = resp['id']
    print(f'  uploaded -> https://youtu.be/{vid}')

    thumb = meta.get('thumbnail')
    if thumb:
        tp = os.path.normpath(os.path.join(HERE, '..', thumb))
        if os.path.isfile(tp):
            try:   # custom thumbnails need a phone-verified channel; the video is up either way
                yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(tp)).execute()
                print('  thumbnail set')
            except HttpError as e:
                print(f'  thumbnail not set: {e.resp.status} {e._get_reason()}')
    return vid


def main(argv):
    if '--auth' in argv:
        channel = argv[argv.index('--auth') + 1]
        if channel not in CHANNELS:
            return f'--auth needs one of {sorted(CHANNELS)}'
        service(channel)
        print(f'{channel}: signed in, token saved')
        return 0

    paths = [a for a in argv if not a.startswith('-')]
    if not paths:
        paths = sorted(glob.glob(os.path.join(HERE, 'meta', '*.json')))

    metas = [(p, json.load(open(p))) for p in paths]
    errs = [e for p, m in metas for e in validate(m, p)]
    if errs:
        print('Metadata problems:')
        for e in errs:
            print('  -', e)
        return 1
    print(f'{len(metas)} file(s) valid.')

    if '--selfcheck' in argv:
        return 0

    clients, results = {}, {}
    for p, m in metas:
        ch = m.get('channel', 'receipts')
        yt = clients.get(ch) or clients.setdefault(ch, service(ch))
        print(f'{os.path.basename(p)}: {m["title"]!r} [{ch}, {m["privacyStatus"]}]')
        results[m['title']] = upload(yt, m, p)

    log = os.path.join(HERE, 'uploaded.json')
    prev = json.load(open(log)) if os.path.exists(log) else {}
    prev.update(results)
    json.dump(prev, open(log, 'w'), indent=1)
    print(f'Logged {len(results)} upload(s) to {log}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
