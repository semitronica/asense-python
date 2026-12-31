# Lambda container image: pandas is too large for a plain zip package.
# Build context is the examples/automation folder (see template.yaml).
FROM public.ecr.aws/lambda/python:3.12
RUN dnf install -y git && pip install --no-cache-dir "git+https://github.com/semitronica/asense-python.git" \
    && dnf remove -y git && dnf clean all
COPY asense_report.py ${LAMBDA_TASK_ROOT}/
COPY lambda-sam/handler.py ${LAMBDA_TASK_ROOT}/
CMD ["handler.lambda_handler"]
