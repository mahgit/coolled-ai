if(FONT STREQUAL "" OR NOT EXISTS "${FONT}" OR IS_DIRECTORY "${FONT}")
    message(FATAL_ERROR "Configure a valid LED_FONT_PATH (font to embed)")
endif()
configure_file("${FONT}" "${OUTPUT}" COPYONLY)
