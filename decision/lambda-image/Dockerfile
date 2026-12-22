FROM public.ecr.aws/lambda/python:3.13

RUN pip install --no-cache-dir "typesafe-sdk==0.7.6" "python-dotenv>=1.2.4,<2" "boto3>=1.34,<2"

COPY led_lambda_handler.py led_control.py decision.py payload_text.py payload_pixel.py ${LAMBDA_TASK_ROOT}/

CMD ["led_lambda_handler.handler"]
