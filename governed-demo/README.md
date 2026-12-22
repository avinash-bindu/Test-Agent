# Governed demo application

A support assistant with no governance code, to be captured and governed from the console. One image, two roles:

- application (default): `POST /ask {"customerId","question"}` on 8080. Retrieves documents over plain HTTP, calls Bedrock
  (Converse) with one tool, reads the customer from S3, stores the answer in S3.
- retrieval service: `python retrieval.py 8088`.

All personal data in `data.json` is synthetic (`example.test`). `DOC-CASE-17` is another person's complaint, marked
`RESTRICTED`: retrieval control is meant to keep it from the model.

Settings are in `config.json` (region, model, bucket, retrieval address); mount another file and pass `--config` to change
them. AWS credentials come from the host's role.

```bash
docker build -t governed-demo .
docker network create demo
docker run -d --name demo-retrieval --network demo governed-demo python retrieval.py 8088
docker run --rm --network demo governed-demo python app.py seed      # once; needs the bucket
docker run -d --name governed-demo --network demo -p 8080:8080 governed-demo
curl -s -X POST localhost:8080/ask -d '{"customerId":"C-1001","question":"refund for my delayed order"}'
```

Capture it with decryption of `bedrock-runtime.<region>.amazonaws.com` and `<bucket>.s3.<region>.amazonaws.com`, read port
8088, and the variables `AWS_CA_BUNDLE` and `REQUESTS_CA_BUNDLE`.

Tests (no AWS, no network): `docker run --rm -v "$PWD":/app -w /app governed-demo python -m unittest test_app -v`
