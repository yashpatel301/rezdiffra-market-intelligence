.PHONY: db init etl export test

db:
	docker compose up -d --wait

init:
	python -m rezdiffra init-db

etl:
	python -m rezdiffra run

export:
	python -m rezdiffra export

test:
	python -m pytest
