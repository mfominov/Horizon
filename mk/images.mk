# Standalone fallback: only Python 3, Git and Docker Buildx are required.
IMAGE_PYTHON ?= python3
export IMAGES IMAGE_TAG IMAGE_PLATFORM IMAGE_PLATFORMS
export IMAGE_REGISTRY IMAGE_NAMESPACE IMAGE_REPOSITORY IMAGE_DRY_RUN

.PHONY: image-help image-list image-check image-build image-push image-publish

image-help:
	@echo 'make image-list                     # list images and build contexts'
	@echo 'make image-build                    # build linux/amd64 and load locally'
	@echo 'make image-build IMAGE_PLATFORM=linux/arm64'
	@echo 'make image-check                    # offline checks of image entrypoints'
	@echo 'make image-push IMAGE_TAG=<version>  # build and publish; no deployment'
	@echo 'IMAGES=<name> IMAGE_REPOSITORY=<registry/namespace/image>'
	@echo 'IMAGE_DRY_RUN=1 prints commands without building or publishing'

image-list:
	@$(IMAGE_PYTHON) scripts/local_images.py list

image-check:
	@$(IMAGE_PYTHON) tests/test_local_images.py

image-build:
	@$(IMAGE_PYTHON) scripts/local_images.py build

image-push:
	@$(IMAGE_PYTHON) scripts/local_images.py push

image-publish: image-push
