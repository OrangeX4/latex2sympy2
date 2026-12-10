from setuptools import setup, find_packages
from codecs import open
from os import path
here = path.abspath(path.dirname(__file__))


setup(
    name="latex2sympy2",
    version="2.0.0.dev0",
    description='Convert latex to sympy with ANTLR and support Matrix, Linear Algebra and CAS functions.',
    long_description_content_type='text/markdown',
    long_description=open(path.join(here, "README.md"), encoding='utf-8').read(),
    # The project's main homepage.
    url='https://github.com/OrangeX4/latex2sympy2',
    # Author details
    author='OrangeX4',
    author_email='318483724@qq.com',
    # Choose your license
    license='MIT',
    classifiers=[
        'Development Status :: 4 - Beta',
        'Intended Audience :: Developers',
        'Intended Audience :: Education',
        'Intended Audience :: Science/Research',
        'License :: OSI Approved :: MIT License',
        'Topic :: Education',
        'Topic :: Scientific/Engineering :: Mathematics',
        'Topic :: Software Development :: Compilers',
        'Topic :: Text Processing :: Markup :: LaTeX',
        'Topic :: Text Processing :: Markup :: Markdown',
        'Programming Language :: Python :: 3',
        'Programming Language :: Python :: 3.9',
        'Programming Language :: Python :: 3.10',
        'Programming Language :: Python :: 3.12',
        'Programming Language :: Python :: 3.13',
        'Programming Language :: Python :: 3.14',
    ],
    python_requires=">=3.9",
    packages=find_packages(exclude=('tests', 'tests.*')),
    py_modules=['asciimath_printer', 'latex2sympy2_normalization', 'latex2sympy2_values'],
    install_requires=[
        'sympy>=1.4',
        'mpmath>=1.3.0',
        'antlr4-python3-runtime==4.11.1'
    ],
)
