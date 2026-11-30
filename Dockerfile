# Phone Senses mock phone helper: try the Hermes plugin without a phone.
# Serves synthetic data only (fake names, +91 9000000xxx numbers). It does not
# touch a real phone; the real helper runs in Termux on Android.
FROM python:3.13-alpine
LABEL org.opencontainers.image.source="https://github.com/LSUDOKO/Phone-Senses" \
      org.opencontainers.image.description="Phone Senses mock phone helper (synthetic data) for trying the Hermes plugin without a phone" \
      org.opencontainers.image.licenses="MIT"
RUN adduser -D -h /home/ps ps && install -d -o ps -m 700 /home/ps/.phone-senses
COPY --chown=ps phone_helper /app/phone_helper
USER ps
WORKDIR /app
VOLUME /home/ps/.phone-senses
EXPOSE 8765
# First start prints a pairing code (also kept in the volume); later starts reuse it.
ENTRYPOINT ["sh", "-c", "[ -s /home/ps/.phone-senses/secret ] || python phone_helper/helper.py --pair; exec python phone_helper/helper.py --mock --host 0.0.0.0 --port 8765 \"$@\"", "--"]
