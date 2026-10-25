# LVRAG Naming Contract

Status: CANONICAL
Established: 2026-10-23

## Components

- Platform: LVRAG
- Retrieval engine: lvrag-engine
- Agent router: lvrag-router
- XiaoZhi adapter: lvrag-xiaozhi

## Role IDs

- guangong
- zhugeliang

## Target service names

- lvrag-router.service
- lvrag-engine@guangong.service
- lvrag-engine@zhugeliang.service

## API

- GET /health
- POST /v1/retrieve

## Rules

1. Use full role IDs in APIs, manifests and configuration.
2. Keep existing GG-ATOM and ZGL-ATOM evidence IDs unchanged.
3. Preserve frozen releases and their SHA256 manifests.
4. Never route solely on an unverified device-id header.
5. Keep each roles private knowledge isolated.
6. Do not rename or replace running legacy services before migration verification.
7. Treat preview, e8 and z4 as historical development identifiers, not component names.

## Existing deployment

- lvrag-guangong: legacy GuanGong RC1 Docker service
- lvrag-universal-guangong.service: existing preview service
- lvrag-universal-zhugeliang.service: existing preview service

The existing service names remain in place until the canonical replacements
have passed functional and rollback testing.
