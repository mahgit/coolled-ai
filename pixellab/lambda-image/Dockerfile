FROM public.ecr.aws/lambda/python:3.13

# プロキシ配下でのビルド (pip) 用。CDK が環境変数から渡す
ARG HTTP_PROXY
ARG HTTPS_PROXY

RUN pip install --no-cache-dir "Pillow>=10.1" "python-dotenv>=1.2.4"

COPY lambda_handler.py animate_pixellab.py animate_pixellab_withtext.py \
     animation_to_json.py generate_pixellab.py image_size.py ${LAMBDA_TASK_ROOT}/

CMD ["lambda_handler.handler"]
