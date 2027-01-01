FROM ghcr.io/valhalla/valhalla-scripted@sha256:f97373a92119a7addbd59d7dbf074a16bcebb518d1b65849639ecdc1d196c6ee

COPY valhalla.json valhalla_tiles.tar admins.sqlite default_speeds.json /custom_files/

ENTRYPOINT ["valhalla_service"]
CMD ["/custom_files/valhalla.json", "1"]
