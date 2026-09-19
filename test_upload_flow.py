import urllib.request
import json

boundary = "---Boundary12345"
gif_bytes = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"

body = (
    b"-----Boundary12345\r\n"
    b'Content-Disposition: form-data; name="file"; filename="test.gif"\r\n'
    b"Content-Type: image/gif\r\n\r\n"
    + gif_bytes
    + b"\r\n"
    b"-----Boundary12345--\r\n"
)

url = "https://shakti-backend-git-1062136750105.europe-west1.run.app/api/community/upload"
headers = {
    "Content-Type": "multipart/form-data; boundary=---Boundary12345",
    "X-User-Id": "test_user_123",
}

req = urllib.request.Request(url, data=body, headers=headers)
try:
    res = urllib.request.urlopen(req, timeout=15)
    data = json.loads(res.read())
    print("UPLOAD RESPONSE:", data)
    m_url = data.get("media_url")
    if m_url.startswith("/"):
        full_url = "https://shakti-backend-git-1062136750105.europe-west1.run.app" + m_url
    else:
        full_url = m_url
    print("FETCHING UPLOADED IMAGE FROM:", full_url)
    img_res = urllib.request.urlopen(full_url, timeout=10)
    print("DOWNLOAD STATUS:", img_res.status, "CONTENT LENGTH:", len(img_res.read()))
except Exception as e:
    print("ERROR:", e)
