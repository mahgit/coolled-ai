idf_component_register(
    SRCS "main.c" "coolled.c" "coolled_protocol.c" "coolled_ble.c" "coolled_mqtt.c"
    INCLUDE_DIRS "." "${CMAKE_CURRENT_BINARY_DIR}"
    PRIV_REQUIRES bt esp_event esp_netif esp_wifi mbedtls mqtt nvs_flash
                  espressif__cjson espressif__freetype
)

# The script's environment variables remain an override for connect.sh.
set(metadata "${CONFIG_LED_AWS_DEVICE_JSON}")
set(root_ca "${CONFIG_LED_AWS_ROOT_CA}")
set(certificate "${CONFIG_LED_AWS_CERTIFICATE}")
set(private_key "${CONFIG_LED_AWS_PRIVATE_KEY}")
set(font "${CONFIG_LED_FONT_PATH}")
if(NOT "$ENV{LED_FONT_PATH}" STREQUAL "")
    set(font "$ENV{LED_FONT_PATH}")
endif()
if(NOT "$ENV{AWS_IOT_DEVICE_JSON_PATH}" STREQUAL "")
    set(metadata "$ENV{AWS_IOT_DEVICE_JSON_PATH}")
endif()
if(NOT "$ENV{AWS_IOT_CERTIFICATE_PATH}" STREQUAL "")
    set(certificate "$ENV{AWS_IOT_CERTIFICATE_PATH}")
endif()
if(NOT "$ENV{AWS_IOT_PRIVATE_KEY_PATH}" STREQUAL "")
    set(private_key "$ENV{AWS_IOT_PRIVATE_KEY_PATH}")
endif()
if(DEFINED ENV{AWS_IOT_ROOT_CA_PATH})
    set(root_ca "$ENV{AWS_IOT_ROOT_CA_PATH}")
endif()

foreach(path_var IN ITEMS metadata certificate private_key root_ca font)
    if(NOT "${${path_var}}" STREQUAL "")
        get_filename_component(${path_var} "${${path_var}}" ABSOLUTE BASE_DIR "${PROJECT_DIR}")
    endif()
endforeach()

set(staged_font "${CMAKE_CURRENT_BINARY_DIR}/coolled_font.ttf")
add_custom_command(
    OUTPUT "${staged_font}"
    COMMAND "${CMAKE_COMMAND}" "-DFONT=${font}" "-DOUTPUT=${staged_font}"
            -P "${CMAKE_CURRENT_LIST_DIR}/prepare_font.cmake"
    DEPENDS "${CMAKE_CURRENT_LIST_DIR}/prepare_font.cmake" ${font}
    VERBATIM
)
add_custom_target(coolled_font DEPENDS "${staged_font}")
add_dependencies(${COMPONENT_LIB} coolled_font)
target_add_binary_data(${COMPONENT_LIB} "${staged_font}" BINARY RENAME_TO coolled_font)

set(inputs "${CMAKE_CURRENT_LIST_DIR}/prepare_credentials.cmake")
foreach(input IN ITEMS "${metadata}" "${certificate}" "${private_key}" "${root_ca}")
    if(NOT input STREQUAL "" AND EXISTS "${input}")
        list(APPEND inputs "${input}")
    endif()
endforeach()

set(config_header "${CMAKE_CURRENT_BINARY_DIR}/aws_iot_config.h")
set(staged_certificate "${CMAKE_CURRENT_BINARY_DIR}/client_certificate.pem")
set(staged_key "${CMAKE_CURRENT_BINARY_DIR}/client_private_key.pem")
set(outputs "${config_header}" "${staged_certificate}" "${staged_key}")
if(NOT root_ca STREQUAL "")
    set(staged_ca "${CMAKE_CURRENT_BINARY_DIR}/server_root_ca.pem")
    list(APPEND outputs "${staged_ca}")
else()
    set(staged_ca "")
    target_compile_definitions(${COMPONENT_LIB} PRIVATE AWS_IOT_USE_CERT_BUNDLE)
endif()
add_custom_command(
    OUTPUT ${outputs}
    COMMAND "${CMAKE_COMMAND}"
        "-DMETADATA=${metadata}"
        "-DCERTIFICATE=${certificate}"
        "-DPRIVATE_KEY=${private_key}"
        "-DROOT_CA=${root_ca}"
        "-DCONFIG_HEADER=${config_header}"
        "-DSTAGED_CERTIFICATE=${staged_certificate}"
        "-DSTAGED_KEY=${staged_key}"
        "-DSTAGED_CA=${staged_ca}"
        -P "${CMAKE_CURRENT_LIST_DIR}/prepare_credentials.cmake"
    DEPENDS ${inputs}
    VERBATIM
)
add_custom_target(aws_iot_credentials
    DEPENDS ${outputs})
add_dependencies(${COMPONENT_LIB} aws_iot_credentials)

target_add_binary_data(${COMPONENT_LIB}
    "${staged_certificate}" TEXT RENAME_TO aws_iot_client_certificate)
target_add_binary_data(${COMPONENT_LIB}
    "${staged_key}" TEXT RENAME_TO aws_iot_private_key)
if(NOT root_ca STREQUAL "")
    target_add_binary_data(${COMPONENT_LIB}
        "${staged_ca}" TEXT RENAME_TO aws_iot_root_ca)
endif()
