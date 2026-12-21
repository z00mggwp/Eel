from setuptools import setup

with open('README.md', encoding='utf-8') as read_me:
    long_description = read_me.read()

setup(
    name='Eel',
    version='0.19.0',
    author='Python Eel Organisation',
    author_email='python-eel@protonmail.com',
    url='https://github.com/python-eel/Eel',
    packages=['eel', 'eel.__pyinstaller'],
    package_data={
        'eel': ['eel.js', 'py.typed'],
    },
    install_requires=['bottle>=0.12.20', 'gevent>=21.12', 'gevent-websocket'],
    entry_points={'pyinstaller40': ['hook-dirs = eel.__pyinstaller:get_hook_dirs']},
    extras_require={
        "jinja2": ['jinja2>=2.10']
    },
    python_requires='>=3.10',
    description='For little HTML GUI applications, with easy Python/JS interop',
    long_description=long_description,
    long_description_content_type='text/markdown',
    keywords=['gui', 'html', 'javascript', 'electron'],
    classifiers=[
        'Development Status :: 3 - Alpha',
        'Natural Language :: English',
        'Operating System :: MacOS',
        'Operating System :: POSIX',
        'Operating System :: Microsoft :: Windows :: Windows 10',
        'Programming Language :: Python :: 3',
        'Programming Language :: Python :: Implementation :: CPython',
        'License :: OSI Approved :: MIT License',
    ],
)
