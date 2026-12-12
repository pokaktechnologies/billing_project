# HR Policy Share API

## Endpoint

```http
POST /hr/policies/{policy_id}/share/
```

The endpoint sends a generated HR Policy PDF to one or more active staff members.

Authentication is required:

```http
Authorization: Bearer <access_token>
```

The request must use `multipart/form-data` because it includes a PDF file.

## Request fields

| Field | Type | Required | Description |
|---|---|---:|---|
| `pdf` | File | Yes | Generated policy PDF. Must be a PDF file. |
| `subject` | String | No | Email subject. Defaults to the policy title. |
| `message` | String | No | Email body. |
| `staff_ids` | JSON array | Required unless `send_to_all=true` | Staff profile IDs or user IDs. Example: `[12, 15, 20]`. |
| `send_to_all` | Boolean string | No | Set to `true` to send to all active staff. |

Use either `staff_ids` or `send_to_all=true`, not both.

## Send to selected staff

```bash
curl -X POST \\
  'https://your-domain.com/hr/policies/18/share/' \\
  -H 'Authorization: Bearer <access_token>' \\
  -F 'pdf=@policy-18.pdf' \\
  -F 'subject=Annual Leave Policy 2026' \\
  -F 'message=Please find the HR policy attached.' \\
  -F 'staff_ids=[12,15,20]'
```

## Send to all active staff

```bash
curl -X POST \\
  'https://your-domain.com/hr/policies/18/share/' \\
  -H 'Authorization: Bearer <access_token>' \\
  -F 'pdf=@policy-18.pdf' \\
  -F 'subject=Annual Leave Policy 2026' \\
  -F 'message=Please find the HR policy attached.' \\
  -F 'send_to_all=true'
```

## Success response

```json
{
  "status": "1",
  "message": "Policy sent successfully.",
  "data": {
    "policy_id": 18,
    "sent": [
      {
        "staff_id": 12,
        "email": "staff@example.com"
      }
    ],
    "failed": []
  }
}
```

The API sends each email separately. If some emails fail, successful and failed recipients are both returned in the response.

## Validation errors

Missing or invalid PDF:

```json
{
  "status": "0",
  "message": "A PDF file is required."
}
```

Missing recipients:

```json
{
  "status": "0",
  "message": "Provide staff_ids or set send_to_all=true."
}
```

No eligible active staff:

```json
{
  "status": "0",
  "message": "No eligible staff members found."
}
```

## Frontend flow

1. Generate or download the policy PDF in the browser.
2. Open a `FormData` object.
3. Append the PDF and recipient fields.
4. POST the `FormData` to the endpoint with the bearer token.
5. Display the `sent` and `failed` lists from the response.

Example:

```javascript
const formData = new FormData();
formData.append("pdf", pdfFile);
formData.append("subject", policy.title);
formData.append("message", "Please find the HR policy attached.");
formData.append("staff_ids", JSON.stringify([12, 15, 20]));

await fetch(`/hr/policies/${policy.id}/share/`, {
  method: "POST",
  headers: {
    Authorization: `Bearer ${accessToken}`,
  },
  body: formData,
});
```

Do not manually set the `Content-Type` header when using `FormData`; the browser sets the multipart boundary automatically.
