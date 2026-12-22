if("${METADATA}" STREQUAL "" OR NOT EXISTS "${METADATA}" OR IS_DIRECTORY "${METADATA}")
    message(FATAL_ERROR
        "AWS IoT device metadata JSON file not found: '${METADATA}'. Set its path in idf.py menuconfig.")
endif()
file(READ "${METADATA}" device_json)
foreach(field IN ITEMS endpoint thing_name)
    string(JSON field_type ERROR_VARIABLE json_error TYPE "${device_json}" "${field}")
    if(NOT json_error STREQUAL "NOTFOUND" OR NOT field_type STREQUAL "STRING")
        message(FATAL_ERROR "${field} in ${METADATA} must be a JSON string.")
    endif()
    string(JSON value ERROR_VARIABLE json_error GET "${device_json}" "${field}")
    if(NOT json_error STREQUAL "NOTFOUND")
        message(FATAL_ERROR "Invalid ${field} in ${METADATA}: ${json_error}")
    endif()
    if(field STREQUAL "endpoint")
        set(ENDPOINT "${value}")
    else()
        set(THING_NAME "${value}")
    endif()
endforeach()

string(LENGTH "${THING_NAME}" thing_length)
if(NOT ENDPOINT MATCHES "^[A-Za-z0-9.-]+$" OR
   NOT THING_NAME MATCHES "^[A-Za-z0-9:_-]+$" OR thing_length GREATER 128)
    message(FATAL_ERROR "Invalid AWS IoT endpoint or thing name in device.json.")
endif()

foreach(input IN ITEMS CERTIFICATE PRIVATE_KEY)
    if("${${input}}" STREQUAL "" OR NOT EXISTS "${${input}}" OR IS_DIRECTORY "${${input}}")
        message(FATAL_ERROR
            "${input} file not found: '${${input}}'. Check AWS IoT settings in idf.py menuconfig.")
    endif()
endforeach()
if(NOT "${ROOT_CA}" STREQUAL "" AND
   (NOT EXISTS "${ROOT_CA}" OR IS_DIRECTORY "${ROOT_CA}"))
    message(FATAL_ERROR
        "ROOT_CA file not found: '${ROOT_CA}'. Check AWS IoT settings in idf.py menuconfig.")
endif()

file(WRITE "${CONFIG_HEADER}"
    "#pragma once\n#define AWS_IOT_ENDPOINT \"${ENDPOINT}\"\n#define AWS_IOT_THING_NAME \"${THING_NAME}\"\n")
configure_file("${CERTIFICATE}" "${STAGED_CERTIFICATE}" COPYONLY)
configure_file("${PRIVATE_KEY}" "${STAGED_KEY}" COPYONLY)
if(NOT "${ROOT_CA}" STREQUAL "")
    configure_file("${ROOT_CA}" "${STAGED_CA}" COPYONLY)
endif()
