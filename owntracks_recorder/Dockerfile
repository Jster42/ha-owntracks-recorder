FROM owntracks/recorder:latest

RUN apk add --no-cache python3

COPY bridge.py /usr/local/bin/bridge.py
COPY run.sh /usr/local/bin/run.sh
RUN chmod +x /usr/local/bin/run.sh /usr/local/bin/bridge.py

ENTRYPOINT ["/usr/local/bin/run.sh"]
